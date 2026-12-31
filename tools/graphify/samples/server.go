package shop

type Server struct{ port int }

func (s *Server) Start() error { return listen(s.port) }

func listen(port int) error { return nil }
