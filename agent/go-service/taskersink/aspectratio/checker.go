package aspectratio

import (
	"fmt"
	"strings"
	"time"

	"e7m/agent/go-service/pkg/i18n"
	"e7m/agent/go-service/pkg/maafocus"
	"e7m/agent/go-service/pkg/pienv"
	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

const (
	targetWidth  = 1280
	targetHeight = 720
)

// AspectRatioChecker 检查 ADB 类控制器的原始分辨率是否为 1280×720。
// 检查逻辑沿用 MaaEnd 的触控端实现。
type AspectRatioChecker struct{}

var _ maa.TaskerEventSink = &AspectRatioChecker{}

// OnTaskerTask 在任务开始时检查原始尺寸，不符合要求时提示并请求停止。
func (*AspectRatioChecker) OnTaskerTask(tasker *maa.Tasker, event maa.EventStatus, detail maa.TaskerTaskDetail) {
	if event != maa.EventStatusStarting || detail.Entry == "MaaTaskerPostStop" || tasker == nil {
		return
	}
	controller := tasker.GetController()
	if controller == nil {
		log.Error().Msg("Failed to get controller from tasker")
		return
	}

	width, height, ok := readResolutionWithRetry(controller)
	if !ok {
		log.Error().
			Int32("width", width).
			Int32("height", height).
			Msg("Failed to read resolution after max retries, skipping resolution check")
		return
	}

	controlType := pienv.ResolveControllerKind(controller)
	if controlType == pienv.ControllerKindUnknown {
		log.Warn().Str("entry", detail.Entry).Msg("Unknown controller type, skipping resolution check")
		return
	}
	if !pienv.IsAdbLikeControllerType(controlType) {
		return
	}

	logger := log.With().
		Int64("task_id", detail.TaskID).
		Str("entry", detail.Entry).
		Str("controller_name", pienv.ControllerName()).
		Str("controller_type", controlType).
		Str("mode", "adb_exact_resolution").
		Int32("width", width).
		Int32("height", height).
		Int("target_width", targetWidth).
		Int("target_height", targetHeight).
		Logger()
	if width == targetWidth && height == targetHeight {
		logger.Debug().Msg("resolution check passed")
		return
	}

	logger.Error().Bool("stop_task", true).Msg("resolution check failed")
	maafocus.PrintLargeContentTrimNewline(resolutionWarning(pienv.ClientName(), controlType, width, height))
	if _, err := tasker.PostStop(); err != nil {
		logger.Error().Err(err).Msg("failed to submit stop request after resolution check failed")
	}
}

func resolutionWarning(client, controlType string, width, height int32) string {
	if client == "MFAAvalonia" {
		return userlog.MFAError(userlog.Text("resolutionTitle"), userlog.Text("resolution", width, height, targetWidth, targetHeight))
	}
	requirement := i18n.T("tasker.aspect_ratio_warning.requirement_exact", targetWidth, targetHeight)
	return i18n.RenderHTML("tasker.aspect_ratio_warning", map[string]any{
		"ControllerType":    displayController(pienv.ControllerName(), controlType),
		"CurrentResolution": fmt.Sprintf("%dx%d", width, height),
		"FollowUpLines":     []string{requirement},
	})
}

func displayController(name, controlType string) string {
	switch controlType {
	case pienv.ControllerKindAdb:
		controlType = "ADB"
	case pienv.ControllerKindPlayCover:
		controlType = "PlayCover"
	}
	if name == "" {
		return controlType
	}
	if strings.EqualFold(name, controlType) {
		return name
	}
	return fmt.Sprintf("%s (%s)", name, controlType)
}

// GetResolution 返回的是上一张截图的原始尺寸。入口节点多为 DirectHit，不会自行截图，
// 因此每次检查都先截一张，避免用户改完分辨率后仍按旧图判断。
func readResolutionWithRetry(controller *maa.Controller) (int32, int32, bool) {
	const maxRetries = 20
	var width, height int32
	for i := 0; i < maxRetries; i++ {
		if job, err := controller.PostScreencap(); err != nil || !job.Wait().Success() {
			log.Debug().
				Int("attempt", i+1).
				Msg("Screencap failed, retrying")
			if i+1 < maxRetries {
				time.Sleep(time.Second)
			}
			continue
		}

		var err error
		width, height, err = controller.GetResolution()
		if err == nil && width > 100 && height > 100 {
			return width, height, true
		}
		if err != nil {
			log.Debug().
				Err(err).
				Int("attempt", i+1).
				Msg("Failed to get resolution after screencap, retrying")
		} else {
			log.Debug().
				Int32("width", width).
				Int32("height", height).
				Int("attempt", i+1).
				Msg("Resolution too small, window may not be ready yet, retrying...")
		}
		if i+1 < maxRetries {
			time.Sleep(time.Second)
		}
	}
	return width, height, false
}
