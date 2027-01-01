# Volymer och återställning

## Skapa volymer

RAR kan dela ett arkiv i delar. Ange en storlek vid ”Dela i volymer” i fönstret Lägg till. Delarna heter oftast `namn.part1.rar`, `namn.part2.rar` och så vidare.

## Öppna en uppsättning

Ha alla delar i samma mapp. Du kan öppna, testa eller packa upp vilken som helst av dem: Day 41 börjar från den första. Saknas någon får du veta namnet.

Äldre uppsättningar med namnen `namn.rar`, `namn.r00`, `namn.r01` går också att öppna.

Delade 7z- och ZIP-filer (`namn.7z.001`) går att öppna, men Day 41 kan inte skapa dem.

## Återställningsdata

Återställningsdata är extra data i ett RAR-arkiv som gör att det kan repareras. Lägg till dem när du skapar arkivet, eller senare med **Skydda arkivet mot skador** (Alt+P).

## Reparera

**Reparera** (Alt+R) skriver en ny kopia i en mapp du väljer; originalet ändras inte. Ett resultatfönster visar vad som räddades. I en volymuppsättning repareras varje volym med sina egna återställningsdata.

## Återställningsvolymer

Det är extra `.rev`-filer, som väljs på fliken Avancerat när du skapar volymer. **Verktyg → Återskapa saknade volymer** bygger upp delar som saknas eller är skadade med hjälp av dem. Återskapande med den äldre typen av namn är inte verifierat.
