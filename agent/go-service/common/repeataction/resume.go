package repeataction

import (
	"crypto/sha256"
	"fmt"
	"strings"
	"time"
	"unicode"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// pendingRetry 只允许恢复本次操作的原观察窗口，不把父级重入当作新首击。
// 摘要只防来源或文字换项，不替代业务自身的页面、目标与回执判断。
type pendingRetry struct {
	Identity     string `json:"Identity,omitempty"`
	Source       retryIdentity
	Until        int64
	BlockedUntil int64 `json:"BlockedUntil,omitempty"`
}

// Exact 沿用严格复认。Path、Value 只用于排除已见变值的重发，
// 不允许用宽松的文字比较证明目标相同。任务锚不保存原文。
type retryIdentity struct {
	Exact string
	Path  string `json:"Path,omitempty"`
	Value string `json:"Value,omitempty"`
}

func (first retryIdentity) changed(next retryIdentity) bool {
	return first.Path != "" && first.Path == next.Path && first.Value != "" && next.Value != "" && first.Value != next.Value
}

func retrySource(first *maa.RecognitionDetail, source string, read func(*maa.RecognitionDetail) string) retryIdentity {
	if first == nil || !first.Hit || first.Name == "" || source == "" {
		return retryIdentity{}
	}
	h := sha256.New()
	var texts []string
	fmt.Fprintf(h, "%q", source)
	var visit func(*maa.RecognitionDetail) bool
	visit = func(d *maa.RecognitionDetail) bool {
		if d == nil {
			return false
		}
		fmt.Fprintf(h, "(%q,%q,%d)", d.Name, d.Algorithm, len(d.CombinedResult))
		switch maa.RecognitionType(d.Algorithm) {
		case maa.RecognitionTypeOCR:
			text := read(d)
			if text == "" {
				return false
			}
			texts = append(texts, text)
		case maa.RecognitionTypeOr:
			last := len(d.CombinedResult) - 1
			return last >= 0 && visit(d.CombinedResult[last])
		}
		for _, c := range d.CombinedResult {
			if !visit(c) {
				return false
			}
		}
		return true
	}
	if !visit(first) {
		return retryIdentity{}
	}
	var id retryIdentity
	if first.Name == source && len(texts) > 0 {
		id.Path = fmt.Sprintf("%x", h.Sum(nil))
		values := sha256.New()
		for _, text := range texts {
			// 固定提示可有空格、全角括号或可选句号。仅排版变化不锁死重试。
			value := strings.Map(func(r rune) rune {
				switch r {
				case '（':
					return '('
				case '）':
					return ')'
				}
				if unicode.IsSpace(r) {
					return -1
				}
				return r
			}, text)
			fmt.Fprintf(values, "%q", strings.TrimRight(value, "。.！!·："))
		}
		id.Value = fmt.Sprintf("%x", values.Sum(nil))
	}
	for _, text := range texts {
		fmt.Fprintf(h, "%q", text)
	}
	id.Exact = fmt.Sprintf("%x", h.Sum(nil))
	return id
}

// 完整恢复后重新观察当前页面，沿用原来的已发次数。普通回跳仍用原期限。
func (p inputPolicy) observeReentry(ctx inputContext, u *inputUsage, identity string, source retryIdentity, window time.Duration) bool {
	if p.Resume == "" {
		return true
	}
	hits, err := ctx.GetHitCount(p.Resume)
	if err != nil || hits < u.ResumeHits {
		return false
	}
	if hits == u.ResumeHits {
		return true
	}
	u.ResumeHits = hits
	// 重寻关或商店日切重进后重新观察当前操作，保留已发送次数。
	switch p.Resume {
	case "EpisodeSeek":
		delete(u.Deadlines, identity)
	case "__SecretShopDateExitPurchase", "__SecretShopUnconfirmedDate", "__ScenePrivateDateToSecretShop":
		delete(u.Deadlines, identity)
		// 日切前的黑屏等待已经结束，重进后不能沿用旧遮挡的截止时间。
		if u.Pending != nil && u.Pending.Identity == identity {
			u.Pending.BlockedUntil = 0
		}
	}
	if u.Sent[identity] == 0 {
		return true // 首击预留时一并保存。
	}
	if u.Pending == nil || u.Pending.Identity != identity {
		u.Pending = &pendingRetry{Identity: identity}
	}
	u.Pending.Source = source
	u.Pending.Until = time.Now().Add(window).UnixNano()
	return u.save(ctx)
}

// 已有同笔记录时，重入首拍本身也可能看到读数变化。
// 变值后仍可在原期限内等结果，不能将这次重入当成新的首击。
func (u *inputUsage) resume(source retryIdentity, window time.Duration) (time.Time, bool) {
	changed := u.Pending != nil && u.Pending.Source.changed(source)
	if changed {
		source = u.Pending.Source
	}
	return u.remaining(source, window), changed
}

func (u *inputUsage) remaining(source retryIdentity, window time.Duration) time.Time {
	if source.Exact == "" || u.Pending == nil || u.Pending.Source != source {
		return time.Time{}
	}
	now := time.Now()
	remaining := time.Unix(0, u.Pending.Until).Sub(now)
	if remaining <= 0 || remaining > window {
		return time.Time{}
	}
	return now.Add(remaining)
}

// 网络提示到末拍才消失也要保存原来源，以便分辨同一提示重现和换提示。
func (u *inputUsage) rememberWindow(ctx inputContext, identity string, source retryIdentity, until, blockedUntil time.Time, network bool) bool {
	if !network && !time.Now().Before(until) {
		return true
	}
	u.Pending = &pendingRetry{Identity: identity, Source: source, Until: until.UnixNano()}
	if !blockedUntil.IsZero() {
		u.Pending.BlockedUntil = blockedUntil.UnixNano()
	}
	return u.save(ctx)
}

func (u *inputUsage) closeWindow(ctx inputContext) bool {
	u.Pending = nil
	return u.save(ctx)
}

func (u *inputUsage) matchesWindow(source retryIdentity, deadline, captured time.Time) bool {
	return u.Pending != nil && u.Pending.Source == source && u.Pending.Until == deadline.UnixNano() &&
		!captured.Before(deadline)
}

// 立即复核原结果，再沿原节拍等到末拍。余期不足一次轮询时仍可确认
// 迟到结果，但不能把相距过近的两张图当作已稳定的补点依据。
func resumeObservation(deadline time.Time, window time.Duration, stopping func() bool, observe func() observation, stable func() bool) observation {
	if stopping() {
		return unknown
	}
	remaining := time.Until(deadline)
	if remaining <= 0 {
		return unknown
	}
	first := observe()
	if stopping() {
		return unknown
	}
	if first == satisfied {
		return satisfied
	}
	if first == unsatisfied && remaining < pollIntervalMs*time.Millisecond {
		first = unknown
	}
	state := observeWindow(deadline, window, pollIntervalMs*time.Millisecond, first, stopping, observe)
	if stopping() || (state == unsatisfied && !stable()) {
		return unknown
	}
	return state
}

// 末位箭头切到专用返回或再次遇到网络提示时，保留已用次数。
// 只有缺少可用观察窗口时才重新取证，外层期限仍约束每一击。
func (u *inputUsage) resumeControl(ctx inputContext, name, identity string, source retryIdentity, window time.Duration, limit int, network bool) bool {
	layer := exitLayer(name)
	u.enterLayer(layer)
	// 公共签到与登录签到的来源不同。已按稳定主体确认是旧页时，
	// 只恢复该页的观察，不继承另一页的剩余窗口，也不重置次数。
	signIn := len(u.SignIns) > 0 && (name == loginSignIn || name == publicSignIn)
	if layer == "" && !network && !signIn || u.Sent[identity] == 0 || u.Sent[identity] >= limit {
		return true
	}
	if (!signIn || u.Pending != nil && u.Pending.Identity == identity) && !u.remaining(source, window).IsZero() {
		return true
	}
	// 同轮普通/版本提示切换，只能为重新核实的新按钮重建观察，不能恢复额度。
	if network && (u.Pending == nil || source.Exact == "" || (name != networkRetry && u.Pending.Source != source)) {
		return false
	}
	u.Pending = &pendingRetry{Identity: identity, Source: source, Until: time.Now().Add(window).UnixNano()}
	return u.save(ctx)
}

// observeWindow 在截止点重新取末帧。常规窗口从首次轮询开始，
// 父级重入可带入刚复核的结果，但两条路径均只允许提前结束等待，不提前补点。
func observeWindow(deadline time.Time, window, delay time.Duration, last observation, stopping func() bool, observe func() observation) observation {
	for !stopping() {
		if last == aborted {
			return unknown
		}
		if last == interrupted {
			// 遮挡只打断连续观察，已发次数和目标身份仍属于原操作。
			deadline = time.Now().Add(window)
		}
		if remaining := time.Until(deadline); remaining > 0 {
			time.Sleep(min(delay, remaining))
			delay = pollIntervalMs * time.Millisecond
		}
		if stopping() {
			return unknown
		}
		// 识别耗时可能跨过截止时间。截止前拍到的画面不能替代窗口末帧。
		final := !time.Now().Before(deadline)
		previous := last
		last = observe()
		if last == interrupted || last == aborted {
			continue
		}
		if last == satisfied {
			if stopping() {
				return unknown
			}
			return satisfied
		}
		if final {
			if previous == unsatisfied && last == unsatisfied {
				return unsatisfied
			}
			return unknown
		}
	}
	return unknown
}
