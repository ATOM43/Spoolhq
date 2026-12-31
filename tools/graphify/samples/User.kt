class User(val name: String) {
    fun greet(): String = hello(name)
}

fun hello(name: String): String = "Hello $name"
