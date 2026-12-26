// Package arena compares opponent lists without controlling battles.
package arena

import (
	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/taskersink/userlog"
)

// Register registers the list comparison recognizers.
func Register() {
	for _, task := range []string{"ArenaNpc", "ArenaPvp"} {
		userlog.RegisterEntry(task+"Start", func() userlog.Reporter { return &battleReport{task: task} }, nil)
	}
	maaregister.Recognition("ArenaRememberOpponents", &opponents{})
	maaregister.Recognition("ArenaNewOpponents", &opponents{compare: true})
}
