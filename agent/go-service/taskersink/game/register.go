// Package game reports only the standalone launch and close entries.
package game

import "e7m/agent/go-service/taskersink/userlog"

// Register binds the independent tasks. Internal restarts have no own report.
func Register() {
	userlog.RegisterEntry("OpenGameToHome", func() userlog.Reporter { return &launch{} }, nil)
	userlog.RegisterEntry("CloseGame", func() userlog.Reporter { return closeGame{} }, nil)
}

type launch struct{ opened, home bool }

// Child checks the direct SubTask results. An enabled subset of the configured
// list can succeed even when SubTask skipped a missing node.
func (r *launch) Child(entry string, success bool) {
	switch entry {
	case "OpenGame":
		r.opened = success
		r.home = false
	case "SceneAnyEnterHome":
		r.home = r.opened && success
	}
}

func (*launch) Action(string, bool) userlog.Message { return nil }

func (r *launch) Finish(name string, success bool) userlog.Message {
	if name != "OpenGameToHome" {
		return nil
	}
	if !success {
		return userlog.Message{{Text: userlog.Text("launchFailed"), Style: "failure"}}
	}
	if !r.home {
		return nil
	}
	return userlog.Message{{Text: userlog.Text("lobby")}}
}

type closeGame struct{}

func (closeGame) Action(name string, starting bool) userlog.Message {
	if starting && name == "CloseGame" {
		return userlog.Message{{Text: userlog.Text("close")}}
	}
	return nil
}

func (closeGame) Finish(name string, success bool) userlog.Message {
	if name != "CloseGame" {
		return nil
	}
	if !success {
		return userlog.Message{{Text: userlog.Text("closeFailed"), Style: "failure"}}
	}
	return userlog.Message{{Text: userlog.Text("closed")}}
}
