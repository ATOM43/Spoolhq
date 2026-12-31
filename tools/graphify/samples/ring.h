#define RING_SIZE 8

struct ring {
    int data[RING_SIZE];
    int head;
};

int ring_push(struct ring *r, int value);
