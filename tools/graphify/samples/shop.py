"""A small shop: the Python sample."""

from dataclasses import dataclass


@dataclass
class Item:
    name: str
    cents: int


class Cart:
    def __init__(self) -> None:
        self.items: list[Item] = []

    def add(self, item: Item) -> None:
        self.items.append(item)

    def total(self) -> int:
        return total_of(self.items)


def total_of(items: list[Item]) -> int:
    return sum(item.cents for item in items)
