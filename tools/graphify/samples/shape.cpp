class Shape {
public:
    virtual double area() const = 0;
};

class Square : public Shape {
public:
    double area() const override { return times(side, side); }
    static double times(double a, double b) { return a * b; }
    double side = 1;
};
