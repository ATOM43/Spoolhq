class Order {
    private final int cents;

    Order(int cents) { this.cents = check(cents); }

    static int check(int cents) { return Math.max(0, cents); }
}
