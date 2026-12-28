// Package exploration verifies choices for Dimensional Exploration.
// Visual references and selection rules adapted from pelierze/EAB 7d08d2e (GPL-3.0).
package exploration

import (
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Register installs the exploration recognizer and its single-input guard.
func Register() {
	t := &target{rounds: make(map[int64]round)}
	if maa.AgentServerAddContextSink(t) == 0 || maa.AgentServerAddTaskerSink(t) == 0 {
		log.Error().Msg("次元探查无法监听候选轮次，停止注册")
		return
	}
	if err := maa.AgentServerRegisterCustomRecognition("ExploreTarget", t); err != nil {
		log.Error().Err(err).Msg("次元探查识别注册失败")
		return
	}
	maa.AgentServerRegisterCustomAction("ExploreVerify", &verify{target: t})
}
