// Package arena compares opponent lists without controlling battles.
package arena

import maa "github.com/MaaXYZ/maa-framework-go/v4"

// Register registers the list comparison recognizers.
func Register() {
	maa.AgentServerRegisterCustomRecognition("ArenaRememberOpponents", &opponents{})
	maa.AgentServerRegisterCustomRecognition("ArenaNewOpponents", &opponents{compare: true})
}
