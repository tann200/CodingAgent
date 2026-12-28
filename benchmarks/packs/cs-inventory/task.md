Our game needs an inventory. Write the class `Inventory` in the namespace `Game` (file `src/Inventory.cs`), using `Item` from `src/Item.cs`, which stays as it is.

- `new Inventory(int slots)`: a fixed number of slots, numbered from 0. Fewer than 1 slot throws `ArgumentOutOfRangeException`.
- `int Add(Item item, int count)`: fills existing stacks of the same item first, from slot 0 upwards, then empty slots, from slot 0 upwards. No stack gets larger than `item.MaxStack`. Returns how many did **not** fit; what fits stays in. Items are the same when their `Id` is the same.
- `bool Remove(string id, int count)`: takes from the last slot backwards. If there are not enough, it returns `false` and changes nothing. An emptied slot becomes empty.
- `int Count(string id)`: how many are in all slots together.
- `(Item Item, int Count)? this[int slot]`: the content of a slot, `null` when it is empty. A slot that does not exist throws `ArgumentOutOfRangeException`.
- `void Move(int from, int to)`: an empty `from` or the same slot twice changes nothing. To an empty slot: moves the stack. To the same kind of item: fills the target up to `MaxStack`, the rest stays in `from`. To another item: the two swap places.
- `void Sort()`: joins stacks of the same item so that at most one stack of each item is not full, orders the items by `Name` (`StringComparer.Ordinal`), and leaves no gap at the front. Within one kind of item the full stacks come before the one that is not full.
- For `Add` and `Remove`, a count of 0 changes nothing (`Add` returns 0, `Remove` returns `true`), and a negative count throws `ArgumentOutOfRangeException`.

Add checks for it to `Program.cs`; `dotnet run` runs them. There is no internet, so do not add packages.
