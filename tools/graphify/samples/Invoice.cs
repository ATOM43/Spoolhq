namespace Shop;

public class Invoice
{
    public int Total() => Round(100);

    private static int Round(int cents) => cents / 10 * 10;
}
