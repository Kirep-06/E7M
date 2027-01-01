// Package worldboss reports confirmed rounds without controlling the task.
package worldboss

import "e7m/agent/go-service/taskersink/userlog"

// Register binds one reporter to each WorldBossStart task.
func Register() {
	userlog.RegisterEntry("WorldBossStart", func() userlog.Reporter {
		return &report{stage: "Navigation"}
	}, nil)
}
