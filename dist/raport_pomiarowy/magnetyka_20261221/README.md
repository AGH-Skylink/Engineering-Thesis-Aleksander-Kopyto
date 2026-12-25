# Magnetyka — cewka CH4

HMP4040 o numerze seryjnym 015386823 odpowiada przez interfejs HO720 (`FTDI::014862160::INSTR`). Podczas prób przy 0,1, 0,25 i 0,5 A zmierzono ustaloną rezystancję około 0,841 Ω. Model cewki kwadratowej o 100 zwojach, bokach 8–9 cm i grubości osiowej 2 cm daje 1,303 mT/A w jej geometrycznym środku, czyli 3,908 mT przy 3 A.

- [Raport geometrii i pomiaru oporu](raport_cewki_i_pola.pdf)
- [Model B(I) i mocy Joule'a](model_cewki.csv)
- [Rzeczywiste odczyty cewki](odczyty_cewki.csv)
- [Profil cewki](../../kalibracja_cewki.json)
- [Odczyt końcowy HMP4040](../../hmp4040_snapshot_20261221.json)
- [Ekran Magnetyka](magnetyka_HMP4040.png) i [dialog skanowania pola](skan_pola.png)
- [Dokumentacja i wzory](../../../docs/KALIBRACJA_CEWKI.md)

Współczynnik 1,303 mT/A jest wartością obliczeniową. W celu pomiarowego wyznaczenia pola w miejscu próbki należy wykorzystać rozszczepienie ODMR przy znanym prądzie. Program automatyzuje tę akwizycję i zapisuje odczyty prądu w każdym punkcie.
