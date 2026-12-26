package poststop

import (
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type PostStop struct{}

var _ maa.CustomActionRunner = &PostStop{}

func (a *PostStop) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if ctx == nil {
		log.Error().Str("component", "PostStop").Msg("missing context")
		return false
	}
	tasker := ctx.GetTasker()
	if tasker == nil {
		log.Error().Str("component", "PostStop").Msg("failed to get tasker")
		return false
	}
	// 只确认停止请求已提交，回调内不等待当前任务退出。
	if _, err := tasker.PostStop(); err != nil {
		log.Error().Err(err).Str("component", "PostStop").Msg("failed to submit stop request")
		return false
	}
	return true
}
