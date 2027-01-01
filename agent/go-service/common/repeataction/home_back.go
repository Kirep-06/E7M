package repeataction

import (
	"encoding/json"
	"image"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// 对照亚卡 home_return.py。只从两个回厅候选的末位进入，其他业务等待不发 Back。
const (
	homeBackKey       = "__E7MHomeBack"
	backPoll          = 500 * time.Millisecond
	backSettle        = 4 * time.Second
	backVerify        = 12 * time.Second
	homeTimeout       = 120 * time.Second
	maxHomeBacks      = 8
	invalidFrameLimit = 90
)

type homeBackState struct {
	Arrival      uint64
	Deadline     time.Time
	Sent         int
	RecoveryOnly bool
}

// 只在真正到达大厅后开始新一轮。普通回跳、重登及加载不能重置时限和次数。
func (s *homeBackState) begin(arrivals uint64, now time.Time) bool {
	if s.Deadline.IsZero() || s.Arrival != arrivals {
		*s = homeBackState{Arrival: arrivals, Deadline: now.Add(homeTimeout)}
	}
	return now.Before(s.Deadline)
}

func (s *homeBackState) reserve(now time.Time) bool {
	if s.RecoveryOnly || s.Sent >= maxHomeBacks || !now.Before(s.Deadline) {
		return false
	}
	s.Sent++
	return true
}

// 复核是本次回厅的一部分，只能使用原回厅和根任务两者中较早的截止时间。
func homeRecoveryDeadline(ctx inputContext, taskDeadline time.Time) time.Time {
	raw, err := ctx.GetAnchor(homeBackKey)
	var state homeBackState
	if err != nil || json.Unmarshal([]byte(raw), &state) != nil || !state.RecoveryOnly {
		return time.Time{}
	}
	arrivals, err := ctx.GetHitCount("__ScenePrivateAnyEnterHomeSuccess")
	if err != nil || state.Arrival != arrivals {
		return time.Time{}
	}
	if state.Deadline.Before(taskDeadline) {
		return state.Deadline
	}
	return taskDeadline
}

// 与亚卡 valid_game_frame 相同，排除黑屏和无内容帧。此处只判断是否有画面，
// 不比较前后帧像素。1280x720 下排除顶部约 3 行。
func validHomeFrame(img *image.RGBA) bool {
	b := img.Bounds()
	var sum, squares, count int64
	for y := b.Min.Y + b.Dy()*5/1080; y < b.Max.Y; y++ {
		for x := b.Min.X; x < b.Max.X; x++ {
			i := img.PixOffset(x, y)
			for _, v := range img.Pix[i : i+3] {
				n := int64(v)
				sum += n
				squares += n * n
				count++
			}
		}
	}
	if count == 0 || sum < 3*count {
		return false
	}
	mean := float64(sum) / float64(count)
	return float64(squares)/float64(count)-mean*mean >= 25
}

// 公共加载节点在内部循环，不一定回到末位候选。成功回厅后锚点即失效。
func homeLoading(ctx *maa.Context) (bool, bool) {
	raw, err := ctx.GetAnchor(homeBackKey)
	if err != nil || raw == "" {
		return false, false
	}
	var state homeBackState
	arrivals, err := ctx.GetHitCount("__ScenePrivateAnyEnterHomeSuccess")
	if err != nil || json.Unmarshal([]byte(raw), &state) != nil {
		return true, false
	}
	if state.Arrival != arrivals {
		return false, false
	}
	task := ctx.GetTasker()
	if task == nil {
		return true, false
	}
	ctrl := task.GetController()
	if ctrl == nil {
		return true, false
	}
	var img *image.RGBA
	for invalid := 0; invalid < invalidFrameLimit && time.Now().Before(state.Deadline) && !task.Stopping(); invalid++ {
		if invalid > 0 {
			time.Sleep(backPoll)
			if task.Stopping() || !time.Now().Before(state.Deadline) {
				return true, false
			}
			job, err := ctrl.PostScreencap()
			if err != nil || job == nil || !job.Wait().Success() {
				return true, false
			}
		}
		img, err = ctrl.CacheImageInto(img)
		if err != nil || img == nil {
			return true, false
		}
		if validHomeFrame(img) {
			return true, true
		}
	}
	log.Warn().Msg("回厅等待超过时限或连续 90 帧无有效画面")
	return true, false
}

func homeBack(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if ctx == nil || arg == nil {
		return false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return false
	}
	ctrl := task.GetController()
	arrivals, err := ctx.GetHitCount("__ScenePrivateAnyEnterHomeSuccess")
	if ctrl == nil || err != nil {
		return false
	}
	var state homeBackState
	if raw, err := ctx.GetAnchor(homeBackKey); err == nil && raw != "" {
		if json.Unmarshal([]byte(raw), &state) != nil {
			return false
		}
	}
	switch arg.CurrentTaskName {
	case "SceneAnyEnterHome", "__ScenePrivateLoginObserve":
		if !state.begin(arrivals, time.Now()) {
			return false
		}
		data, err := json.Marshal(state)
		return err == nil && ctx.SetAnchor(homeBackKey, string(data)) == nil
	case "__ScenePrivateHomeBack":
		if state.Deadline.IsZero() || state.Arrival != arrivals {
			return false
		}
	default:
		return false
	}
	active := func() bool { return !task.Stopping() && time.Now().Before(state.Deadline) }
	pause := func(delay time.Duration) bool {
		end := time.Now().Add(delay)
		for active() {
			if left := time.Until(end); left > 0 {
				time.Sleep(min(left, 100*time.Millisecond))
			} else {
				return true
			}
		}
		return false
	}
	// 只有 unknown 能到这里。按键后遇到任何已知页面都交回原候选重新定位，
	// 包括退出确认框、网络、加载和战斗，不能继续按键。
	recoverHome := func() bool {
		if !active() || !ctrl.Connected() {
			return false
		}
		result, err := ctx.RunTask("__ScenePrivateRecoverHomeBack")
		return err == nil && result != nil && result.Status.Success() && !task.Stopping()
	}
	if state.RecoveryOnly {
		return recoverHome()
	}
	invalid, stable, ineffective := 0, 0, 0
	var verifyUntil time.Time
	var img *image.RGBA
	for active() {
		job, err := ctrl.PostScreencap()
		if err != nil || job == nil || !job.Wait().Success() || !active() {
			return false
		}
		img, err = ctrl.CacheImageInto(img)
		if err != nil || img == nil {
			return false
		}
		if !validHomeFrame(img) {
			invalid++
			if invalid >= invalidFrameLimit || !pause(backPoll) {
				return false
			}
			continue
		}
		invalid = 0
		observed, err := ctx.RunRecognition("__ScenePrivateHomeBackKnown", img)
		if err != nil || observed == nil || !active() {
			return false
		}
		if observed.Hit {
			log.Info().Int("backs", state.Sent).Msg("回厅已识别页面，交回公共导航")
			return true
		}
		if !verifyUntil.IsZero() {
			if time.Now().Before(verifyUntil) {
				if !pause(backPoll) {
					return false
				}
				continue
			}
			ineffective++
			if ineffective >= 2 {
				// 复核中画面变化会回跳，直到确实到达大厅前都不得再按返回。
				state.RecoveryOnly = true
				data, err := json.Marshal(state)
				if err != nil || ctx.SetAnchor(homeBackKey, string(data)) != nil {
					return false
				}
				log.Warn().Msg("回厅连续两次返回无效，停止按键并复核未知画面")
				return recoverHome()
			}
			verifyUntil = time.Time{}
			stable = 0
		}
		stable++
		if stable < 2 {
			if !pause(backPoll) {
				return false
			}
			continue
		}
		if !state.reserve(time.Now()) {
			return false
		}
		data, err := json.Marshal(state)
		if err != nil || ctx.SetAnchor(homeBackKey, string(data)) != nil || !active() {
			return false
		}
		log.Info().Int("backs", state.Sent).Msg("未知页面受控返回")
		key, err := ctrl.PostClickKey(4)
		if err != nil || key == nil || !key.Wait().Success() || !pause(backSettle) {
			return false
		}
		verifyUntil = time.Now().Add(backVerify)
	}
	return false
}
