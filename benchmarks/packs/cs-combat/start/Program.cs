using Combat;

var failed = 0;
void Check(string name, bool good)
{
    Console.WriteLine($"{(good ? "ok  " : "FAIL")} {name}");
    if (!good) failed++;
}

var knight = new Unit("knight", 30, armor: 2);
knight.Hit(7);
Check("armor lowers a hit", knight.Health == 25);

var mage = new Unit("mage", 20, shield: 10);
mage.Hit(4);
Check("the shield takes a small hit", mage.Shield == 6 && mage.Health == 20);

return failed;
