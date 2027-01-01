# Teckenkodning för namn

Gamla arkiv visar ibland filnamn med konstiga tecken, till exempel rutor eller fel bokstäver. Det händer när namnen har lagrats i en gammal teckentabell i stället för Unicode. Det är vanligt i ZIP-filer från gamla Windows- eller DOS-datorer och i gamla RAR- och TAR-arkiv.

## Välja teckentabell

Öppna arkivet och välj sedan **Inställningar → Teckenkodning för namn**. Välj en teckentabell, till exempel:

- CP437 för DOS i USA
- CP850 för DOS i Västeuropa
- CP852 för DOS i Centraleuropa
- CP866 för DOS med kyrilliska
- Windows-1251 för kyrilliskt Windows

Day 41 läser in listan på nytt och statusraden visar hur namnen läses. Prova en annan tabell om det fortfarande ser fel ut. ”Som lagrat” går tillbaka.

## Att tänka på

- Valet gäller så länge arkivet är öppet och används när du packar upp det. Det sparas inte.
- Medan en tabell är vald kan du inte ta bort, byta namn eller kommentera. Gå tillbaka till ”Som lagrat” först.
- Nyare RAR-arkiv, 7z och ARJ lagrar namnen som Unicode. Valet gör ingenting för dem.
- Kan namnen inte läsas med vald tabell misslyckas inläsningen, och den tidigare listan står kvar.
- Sök, Testa och Reparera använder namnen som de är lagrade.
- Stödet för gamla RAR4 är begränsat: volymuppsättningar kan inte läsas så här.
