class Build {
    def run() { return compile('main') }

    def compile(String name) { return name + '.class' }
}
