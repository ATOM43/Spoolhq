#include "ring.h"

static int next(int at) { return (at + 1) % RING_SIZE; }

int ring_push(struct ring *r, int value) {
    r->data[r->head] = value;
    r->head = next(r->head);
    return r->head;
}
