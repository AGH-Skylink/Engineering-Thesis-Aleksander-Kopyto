"""Fit a common coil field to a series of measured CW ODMR spectra.

The model uses the spin-1 Hamiltonian in the four tetrahedral NV frames,
with independent optical baseline, overall contrast and linewidth per spectrum.
The transverse zero-field splitting E can be fitted as a common parameter,
together with the secular 14N hyperfine structure. Near zero field E splits
each resonance into a doublet, so the Zeeman splitting grows as
sqrt(E² + (γB∥)²) rather than linearly.
The reported vector is in a symmetry-equivalent crystal frame.
"""

from dataclasses import dataclass
import math

import numpy as np
from scipy.optimize import least_squares, minimize_scalar

from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT, N14_AXIAL_HYPERFINE_MHZ, NV_AXES


@dataclass(frozen=True)
class FieldSpectrum:
    current_a: float
    x_mhz: np.ndarray
    y: np.ndarray

    @property
    def noise(self):
        delta = np.diff(self.y,n=2)
        return max(float(np.median(np.abs(delta-np.median(delta)))/(.67449*math.sqrt(6))),.03)


@dataclass
class FieldModel:
    direction: str
    variable_d: bool
    strain_mhz: float
    vector_mt_per_a: np.ndarray
    projection_factors: np.ndarray
    weights: np.ndarray
    zero_field_mhz: np.ndarray
    widths_mhz: np.ndarray
    frequency_mhz: np.ndarray
    fitted: list
    magnitude_std_mt_per_a: float | None
    bic: float
    weighted_rss: float
    scan_r_squared: list
    strain_std_mhz: float | None = None
    strain_fitted: bool = False
    hyperfine: bool = False

    @property
    def magnitude_mt_per_a(self):
        return float(np.linalg.norm(self.vector_mt_per_a))

    def summary(self):
        return {"direction":self.direction,"variable_d":self.variable_d,"strain_mhz":self.strain_mhz,
                "strain_std_mhz":self.strain_std_mhz,"strain_fitted":self.strain_fitted,"hyperfine_14n":self.hyperfine,
                "magnitude_mt_per_a":self.magnitude_mt_per_a,"magnitude_std_mt_per_a":self.magnitude_std_mt_per_a,
                "vector_mt_per_a":self.vector_mt_per_a.tolist(),"projection_factors_mt_per_a":self.projection_factors.tolist(),
                "orientation_weights":self.weights.tolist(),"D_mhz":self.zero_field_mhz.tolist(),
                "linewidths_mhz":self.widths_mhz.tolist(),"bic":self.bic,"weighted_rss":self.weighted_rss,
                "scan_r_squared":self.scan_r_squared,"transition_frequencies_mhz":self.frequency_mhz.tolist()}


def spin1_transitions(currents, magnitude, projections, d, strain_mhz=0., hyperfine=False):
    """Return the transitions for each NV group (MHz), including transverse field.

    Without hyperfine the last axis holds the two transitions. With the
    secular 14N term A∥·S_z·I_z it holds them for m_I = -1, 0, +1 in turn.
    """
    field=np.asarray(currents,dtype=float)[:,None]*magnitude
    axial=field*np.asarray(projections,dtype=float)[None,:]
    transverse=np.sqrt(np.maximum(0,field**2-axial**2))
    transitions=[]
    for state in ((-1,0,1) if hyperfine else (0,)):
        zeeman=GAMMA_MHZ_PER_MT*axial+N14_AXIAL_HYPERFINE_MHZ*state
        h=np.zeros(axial.shape+(3,3))
        h[...,0,0]=np.asarray(d)[:,None]+zeeman
        h[...,2,2]=np.asarray(d)[:,None]-zeeman
        h[...,0,1]=h[...,1,0]=h[...,1,2]=h[...,2,1]=GAMMA_MHZ_PER_MT*transverse/math.sqrt(2)
        h[...,0,2]=h[...,2,0]=strain_mhz
        energy=np.linalg.eigvalsh(h)
        transitions.append(energy[...,1:]-energy[...,:1])
    return np.concatenate(transitions,axis=-1)


def _profile_fit(scan, frequencies, weights, width, reference):
    profile=np.sum(weights[:,None]*np.sum(1/(1+4*((scan.x_mhz[None,None,:]-frequencies[:,:,None])/width)**2),axis=1),axis=0)
    baseline=np.column_stack((np.ones_like(scan.x_mhz),(scan.x_mhz-reference)/np.ptp(scan.x_mhz)))
    design=np.column_stack((baseline,profile))
    coefficients=np.linalg.lstsq(design,scan.y,rcond=None)[0]
    if coefficients[-1]<0:
        return baseline@np.linalg.lstsq(baseline,scan.y,rcond=None)[0]
    return design@coefficients


def fit_field_model(spectra, reference_mhz, initial_factor, direction="free", *, variable_d=False, strain_mhz=0.,
                    fit_strain=False, hyperfine=False, shared_width=False):
    """Joint, weighted least-squares fit to the original contrast samples.

    With fit_strain, E is one common parameter started from strain_mhz.
    hyperfine adds the unresolved 14N triplet and shared_width uses one
    linewidth for all spectra recorded at the same microwave power.
    """
    scans=tuple(spectra);n=len(scans)
    if n<3 or len({scan.current_a for scan in scans})<3:
        raise ValueError("Kalibracja wspólnego pola wymaga przynajmniej trzech różnych prądów.")
    if any(len(s.x_mhz)<12 or len(s.x_mhz)!=len(s.y) or np.any(np.diff(s.x_mhz)<=0) or not np.all(np.isfinite(s.y)) for s in scans):
        raise ValueError("Niepoprawne widmo do wspólnego dopasowania pola.")
    currents=np.array([s.current_a for s in scans]);noise=np.array([s.noise for s in scans]);general=direction=="free"
    scale=float(np.clip(initial_factor,.05,2.))
    if general:
        groups,nf=4,3
        vectors=((1,1,.02),(1,.02,.02),(1,1,1),(1,.65,.2),(.4,1,.4),(.2,.6,1))
        seeds=[scale*np.asarray(v)/np.linalg.norm(v) for v in vectors]
        field_low,field_high=[0.]*3,[2.5]*3
    else:
        axis_map={"100":(1,0,0),"110":(1,1,0),"111":(1,1,1)}
        if direction not in axis_map:
            raise ValueError("Nieznana orientacja modelu pola.")
        unit=np.array(axis_map[direction],dtype=float);unit/=np.linalg.norm(unit)
        projections=np.unique(np.round(np.abs(NV_AXES@unit),10))
        groups,nf=len(projections),1
        seeds=[(float(np.clip(scale*ratio,.02,2.4)),) for ratio in (1.,.65,1.5)]
        field_low,field_high=[.01],[2.5]
    nd=n if variable_d else 1
    ns=int(bool(fit_strain));nw=1 if shared_width else n

    def parameters(p):
        if general:
            vector=p[:3];magnitude=float(np.linalg.norm(vector));pr=np.abs(NV_AXES@vector)/max(magnitude,1e-12)
        else:
            magnitude=float(p[0]);vector=magnitude*unit;pr=projections
        d=p[nf:nf+nd]+reference_mhz
        if not variable_d:d=np.full(n,d[0])
        strain=p[nf+nd] if fit_strain else strain_mhz
        index=nf+nd+ns
        widths=np.resize(p[index:index+nw],n);weights=np.exp(np.r_[p[index+nw:],0]);weights/=weights.sum()
        return magnitude,vector,pr,d,widths,weights,strain

    def residual(p,details=False):
        magnitude,vector,pr,d,widths,weights,strain=parameters(p)
        frequencies=spin1_transitions(currents,magnitude,pr,d,strain,hyperfine)
        predictions=[_profile_fit(scan,freq,weights,width,reference_mhz) for scan,freq,width in zip(scans,frequencies,widths)]
        difference=np.concatenate([(pred-scan.y)/sigma for scan,pred,sigma in zip(scans,predictions,noise)])
        return (difference,frequencies,predictions) if details else difference

    lower=np.r_[field_low,np.full(nd,-3.),np.zeros(ns),np.full(nw,3.),np.full(groups-1,-5.)]
    upper=np.r_[field_high,np.full(nd,3.),np.full(ns,10.),np.full(nw,30.),np.full(groups-1,5.)]
    best=None
    for seed in seeds:
        initial=np.r_[seed,np.zeros(nd),np.full(ns,float(np.clip(strain_mhz,.5,9.5)) if fit_strain else []),np.full(nw,10.),np.zeros(groups-1)]
        result=least_squares(residual,initial,bounds=(lower,upper),x_scale="jac",max_nfev=350)
        rss=float(result.fun@result.fun)
        if result.success and (best is None or rss<best[0]):best=(rss,result)
    if best is None:raise ValueError("Nie udało się dopasować wspólnego modelu pola.")
    rss,result=best;mag,vector,pr,d,widths,weights,strain=parameters(result.x)
    residuals,frequencies,predictions=residual(result.x,True)
    count=len(residuals);parameter_count=len(result.x)+3*n
    bic=count*math.log(max(rss/count,np.finfo(float).tiny))+parameter_count*math.log(count)
    uncertainty=strain_std=None
    if count>parameter_count and mag>0 and np.linalg.matrix_rank(result.jac)==len(result.x):
        covariance=np.linalg.pinv(result.jac.T@result.jac)*rss/(count-parameter_count)
        gradient=np.r_[vector/mag if general else [1.],np.zeros(len(result.x)-nf)]
        uncertainty=float(math.sqrt(max(0,gradient@covariance@gradient)))
        if fit_strain:
            strain_std=float(math.sqrt(max(0,covariance[nf+nd,nf+nd])))
    r_squared=[]
    for scan,pred in zip(scans,predictions):
        variation=float(np.sum((scan.y-scan.y.mean())**2))
        r_squared.append(float(1-np.sum((scan.y-pred)**2)/variation) if variation>0 else None)
    return FieldModel(direction,variable_d,float(strain),vector,pr*mag,weights,d,widths,frequencies,predictions,uncertainty,float(bic),rss,r_squared,
                      strain_std,bool(fit_strain),bool(hyperfine))


def held_out_error(model, scan, reference_mhz):
    """Fit only the held-out linewidth and optical amplitude/baseline."""
    magnitude=model.magnitude_mt_per_a
    frequencies=spin1_transitions([scan.current_a],magnitude,model.projection_factors/magnitude,
                                  [float(np.mean(model.zero_field_mhz))],model.strain_mhz,model.hyperfine)[0]
    def error(width):
        prediction=_profile_fit(scan,frequencies,model.weights,width,reference_mhz)
        return float(np.mean((prediction-scan.y)**2))
    value=minimize_scalar(error,bounds=(3.,30.),method="bounded")
    return float(math.sqrt(value.fun))
