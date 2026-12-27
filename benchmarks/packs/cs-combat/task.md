The fighting rules of our game are in `src/`. Players report:

1. Damage larger than the shield disappears: with 5 shield and 12 damage, a unit must lose the shield and 7 health. Now it loses only the shield.
2. Armor lowers every hit by its value, but a hit that does any damage at all must always do at least 1. Now a strong armor even heals the unit. A hit of 0 does nothing. Armor is applied before the shield.
3. Healing lifts units above their maximum health, and it brings dead units back to life. Neither may happen.
4. Poison: applying poison to a unit that is already poisoned must keep the larger damage per turn and the longer duration of the two, not add them up. Poison ignores armor and shield. It hurts at the end of each turn, for exactly the number of turns that was given.
5. `Battle.NextUnit()` must skip dead units and go round in the order in which the units were added. When a unit dies, nobody else may lose a turn. When all are dead, it returns `null`. Now it sometimes skips living units after a death.

Fix the rules; keep the public names. `dotnet run` runs our checks in `Program.cs`. There is no internet, so do not add packages.
