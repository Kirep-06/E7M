// Package taskfail offers feedback only for a proven, terminal configuration error.
package taskfail

import (
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

var active = &sink{roots: make(map[int64]root)}

// Register attaches the independent task failure listener to this agent.
func Register() {
	if maa.AgentServerAddTaskerSink(active) == 0 {
		log.Error().Str("component", "taskfail").Msg("failed to register task failure listener")
	}
}

// Clear discards incomplete tasks when the agent session ends.
func Clear() {
	active.Lock()
	defer active.Unlock()
	clear(active.roots)
}
