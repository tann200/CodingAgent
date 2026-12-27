using Game;

var failed = 0;
void Check(string name, bool good)
{
    Console.WriteLine($"{(good ? "ok  " : "FAIL")} {name}");
    if (!good) failed++;
}

Check("an item has a name", new Item("wood", "Wood", 20).Name == "Wood");

return failed;
