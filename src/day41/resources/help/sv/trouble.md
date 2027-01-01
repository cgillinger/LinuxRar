# När något går fel

## RAR saknas

Ett meddelande säger att rar inte hittades. Välj Hjälp → Skaffa RAR, eller knappen i meddelandet. Se [RAR och din licens](rar-engine.md).

## RAR är gammalt

Är ditt `rar` äldre än version 7.30 varnar Day 41 vid start. Version 7.30 rättar ett säkerhetsproblem där filer kunde skrivas utanför målmappen. Uppdatera det.

## Ett annat format går inte att öppna

7z kräver paketet `7zip`, och flera andra format kräver `libarchive`. Installera dem med distributionens pakethanterare.

## Ett skadat arkiv

Prova **Reparera** om det är ett RAR-arkiv. Vid uppackning räddar ”Behåll trasiga filer” det som går. Se [Volymer och återställning](volumes.md).

## Det går inte att skriva

Kontrollera att det finns ledigt utrymme och att du får skriva i mappen.

## Var filerna hamnar

Uppackade filer hamnar i den målmapp du valde. Med Packa upp utan bekräftelse är det en mapp med arkivets namn, bredvid arkivet. Reparerade arkiv är nya kopior i mappen du valde.

## Rapportera ett problem

Skapa ett ärende på [GitHub](https://github.com/cgillinger/day41/issues). Beskriv vad du gjorde och vad som hände. Har meddelandet en knapp **Detaljer** kan du kopiera den tekniska texten och bifoga den, efter att ha kontrollerat att den inte innehåller något privat. Bifoga aldrig en `rarreg.key`-fil, ett lösenord eller ett privat arkiv.
