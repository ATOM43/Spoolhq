struct Player {
    var name: String

    func label() -> String { return upper(name) }
}

func upper(_ text: String) -> String { return text.uppercased() }
