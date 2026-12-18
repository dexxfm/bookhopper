class _Log:
    def __init__(self, stream):
        self.stream = stream

    def __call__(self, *args):
        self.stream.write((" ".join(map(str, args)) + "\n").encode("utf-8"))

    info = debug = warn = error = exception = __call__


def create_log(ostream=None):
    return _Log(ostream)
