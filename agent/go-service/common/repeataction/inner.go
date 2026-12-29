package repeataction

import (
	"encoding/json"
	"maps"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// RunAction 不携带父识别编号。只转发本次已复核的引用，不保存跨回调句柄。
type innerSample struct {
	Task, ID     int64
	Step, Source string
}

func bindInner(action map[string]any, sample innerSample) (map[string]any, bool) {
	p, ok := action["param"].(map[string]any)
	if !ok || sample.ID <= 0 || sample.Task <= 0 || sample.Step == "" || sample.Source == "" {
		return nil, false
	}
	params := map[string]any{}
	if raw, exists := p["custom_action_param"]; exists {
		v, ok := raw.(map[string]any)
		if !ok || v == nil {
			return nil, false
		}
		params = maps.Clone(v)
	}
	params["__repeat"] = sample
	out := maps.Clone(p)
	out["custom_action_param"] = params
	return map[string]any{"type": "Custom", "param": out}, true
}

// InnerArg 从当前任务还原嵌套动作的原步骤、业务参数和当拍识别树。
func InnerArg(ctx *maa.Context, arg *maa.CustomActionArg) (*maa.CustomActionArg, bool) {
	if ctx == nil || arg == nil || arg.CurrentTaskName != innerActionEntry {
		return nil, false
	}
	var p map[string]json.RawMessage
	var ref innerSample
	if json.Unmarshal([]byte(arg.CustomActionParam), &p) != nil || json.Unmarshal(p["__repeat"], &ref) != nil || ref.Task <= 0 || ref.Task != arg.TaskID || ref.Task != ctx.GetTaskJob().ID() || ref.ID <= 0 || ref.Step == "" {
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	d, err := task.GetRecognitionDetail(ref.ID)
	if err != nil || d == nil || !d.Hit || d.ID != ref.ID || d.Name != ref.Source || d.Box != arg.Box || d.Box[2] <= 0 || d.Box[3] <= 0 {
		return nil, false
	}
	delete(p, "__repeat")
	raw, err := json.Marshal(p)
	if err != nil {
		return nil, false
	}
	out := *arg
	out.CurrentTaskName = ref.Step
	out.CustomActionParam = string(raw)
	d.Name = ref.Step
	out.RecognitionDetail = d
	return &out, true
}

func innerAction(ctx *maa.Context, arg *maa.CustomActionArg, action map[string]any, source string, id int64) (map[string]any, bool) {
	b, err := recogtarget.Resolve(ctx, source)
	if err != nil {
		return nil, false
	}
	return bindInner(action, innerSample{arg.TaskID, id, arg.CurrentTaskName, b.Source})
}

// inputIdentity 只接受一个业务标识。组合识别不能从未命中的候选取值。
func inputIdentity(d *maa.RecognitionDetail) string {
	if d == nil {
		return ""
	}
	switch maa.RecognitionType(d.Algorithm) {
	case maa.RecognitionTypeOr:
		if n := len(d.CombinedResult); n > 0 {
			return inputIdentity(d.CombinedResult[n-1])
		}
	case maa.RecognitionTypeAnd:
		var value string
		for _, c := range d.CombinedResult {
			if id := inputIdentity(c); id != "" {
				if value != "" {
					return ""
				}
				value = id
			}
		}
		return value
	case maa.RecognitionTypeCustom:
		if d.Results == nil || d.Results.Best == nil {
			return ""
		}
		c, ok := d.Results.Best.AsCustom()
		var v struct{ InputIdentity string }
		if ok && c != nil && json.Unmarshal([]byte(c.Detail), &v) == nil {
			return v.InputIdentity
		}
	}
	return ""
}
