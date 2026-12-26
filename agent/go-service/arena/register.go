// Package arena compares opponent lists without controlling battles.
package arena

import (
	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// Register registers the list comparison recognizers.
func Register() {
	for _, task := range []string{"ArenaNpc", "ArenaPvp"} {
		userlog.RegisterEntry(task+"Start", func() userlog.Reporter { return &battleReport{task: task} }, nil)
	}
	maa.AgentServerRegisterCustomRecognition("ArenaRememberOpponents", &opponents{})
	maa.AgentServerRegisterCustomRecognition("ArenaNewOpponents", &opponents{compare: true})
}
