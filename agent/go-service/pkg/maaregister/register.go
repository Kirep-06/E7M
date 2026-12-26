// Package maaregister 记录单个组件的注册错误，允许后续组件继续注册。
package maaregister

import (
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Action registers a custom action with the agent server.
func Action(name string, action maa.CustomActionRunner) {
	if err := maa.AgentServerRegisterCustomAction(name, action); err != nil {
		log.Error().Err(err).Str("component", name).Msg("failed to register custom action")
	}
}

// Recognition registers a custom recognition with the agent server.
func Recognition(name string, recognition maa.CustomRecognitionRunner) {
	if err := maa.AgentServerRegisterCustomRecognition(name, recognition); err != nil {
		log.Error().Err(err).Str("component", name).Msg("failed to register custom recognition")
	}
}
