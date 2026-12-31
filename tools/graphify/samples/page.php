<?php

class Page
{
    public function show(): string
    {
        return title("Shop");
    }
}

function title(string $text): string
{
    return "<h1>" . $text . "</h1>";
}
