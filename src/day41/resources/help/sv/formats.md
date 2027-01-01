# Arkivformat

Vad du kan göra beror på formatet.

| Format | Öppna och packa upp | Skapa | Ändra |
|---|---|---|---|
| RAR | Ja | Ja | Ja |
| ZIP | Ja | Ja | Ja |
| 7z | Ja | Ja | Ja |
| TAR, okomprimerad eller packad med GZ, BZ2, XZ eller ZST | Ja | Ja | Ja |
| ISO, CAB, ARJ, LZH, CPIO, DEB, RPM, XAR, enstaka packade filer | Ja | Nej | Nej |

”Ändra” betyder att lägga till i ett befintligt arkiv samt ta bort och byta namn i det. Bara RAR- och ZIP-arkiv har kommentarer.

Det ändrade arkivet skrivs som en ny fil bredvid det gamla, kontrolleras och läggs först därefter på dess plats, så det krävs ledigt utrymme för den. När ett TAR-arkiv ändras packas hela arkivet om, på komprimeringens normalnivå. Låsning, återställningsdata, reparation och återställningsvolymer finns bara för RAR.

## Det här behövs

RAR kräver RARLAB:s program, se [RAR och din licens](rar-engine.md). De andra formaten behöver `libarchive` och `7z` från din Linuxdistribution. De kräver ingen licens.

## Testa och visa

Alla format som går att öppna går också att testa, och filerna i dem kan visas och kopieras ut till en mapp på disken.

## Kommentarer och lås

Ett låst RAR-arkiv kan inte ändras. Arkivets kommentar visas till höger om listan; Inställningar → Fillista → Kommentarsfält döljer den.
