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

// OnFrame registers a fixed business decision. The module owns all inputs.
// A failed read invalidates the decision even if the predicate would accept a miss.
func OnFrame(name string, decide func(hit func(string) bool) bool) {
	Recognition(name, maa.CustomRecognitionFunc(func(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
		if ctx == nil || a == nil || a.Img == nil {
			return nil, false
		}
		valid := true
		hit := func(node string) bool {
			if !valid {
				return false
			}
			d, err := ctx.RunRecognition(node, a.Img)
			if err != nil || d == nil {
				valid = false
				log.Warn().Err(err).Str("component", name).Str("node", node).Msg("业务状态识别失败")
				return false
			}
			return d.Hit
		}
		if !decide(hit) || !valid {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: a.Roi}, true
	}))
}
