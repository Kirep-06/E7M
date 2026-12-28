package recogtarget

import (
	"encoding/json"
	"errors"
	"strings"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// Binding 将仅供读取的原节点与其前置复核档位关联。
type Binding struct {
	Source       string `json:"source"`
	PositionRisk string `json:"position_risk"`
}

// Resolve 解析有效来源。普通节点原样返回，禁止递归引用和同一动作声明不同档位。
func Resolve(ctx *maa.Context, name string) (Binding, error) {
	if ctx == nil || name == "" {
		return Binding{}, errors.New("missing recognition")
	}
	n, err := ctx.GetNode(name)
	if err != nil || n == nil || n.Recognition == nil {
		return Binding{}, errors.New("missing source node")
	}
	p, ok := n.Recognition.Param.(*maa.CustomRecognitionParam)
	if !ok || p.CustomRecognition != "VerifyTarget" {
		return Binding{Source: name}, nil
	}
	raw, err := json.Marshal(p.CustomRecognitionParam)
	var b Binding
	if err != nil || json.Unmarshal(raw, &b) != nil || strings.TrimSpace(b.Source) == "" || b.Source == name || b.PositionRisk == "" {
		return Binding{}, errors.New("invalid VerifyTarget source")
	}
	if n.Action != nil {
		if a, ok := n.Action.Param.(*maa.CustomActionParam); ok && (a.CustomAction == "RepeatUntilFoundAction" || a.CustomAction == "RepeatUntilNotFoundAction") {
			params, ok := a.CustomActionParam.(map[string]any)
			if !ok || params["position_risk"] != b.PositionRisk {
				return Binding{}, errors.New("inconsistent repeat risk")
			}
		}
	}
	return b, nil
}

type sampleRef struct {
	Task   int64  `json:"task"`
	Name   string `json:"node"`
	Source string `json:"source"`
	ID     int64  `json:"id"`
}

// Wrap 只透传本次实际识别的编号，避免复制整个识别树或保存原图、原文。
func Wrap(arg *maa.CustomRecognitionArg, d *maa.RecognitionDetail) (*maa.CustomRecognitionResult, bool) {
	if arg == nil || arg.TaskID <= 0 || d == nil || !d.Hit || d.ID <= 0 || d.Name == "" || d.Name == arg.CurrentTaskName {
		return nil, false
	}
	raw, err := json.Marshal(sampleRef{arg.TaskID, arg.CurrentTaskName, d.Name, d.ID})
	if err != nil {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: d.Box, Detail: string(raw)}, true
}

// Unwrap 仅解开 VerifyTarget，保留调用节点名供补点和业务报表按原层级取值。
// 识别树失效、任务或框不匹配时均不允许使用外层 Custom 代替。
func Unwrap(ctx *maa.Context, d *maa.RecognitionDetail) (*maa.RecognitionDetail, error) {
	if d == nil || !d.Hit || d.Name == "" {
		return nil, errors.New("missing recognition hit")
	}
	if d.Algorithm != "Custom" {
		return d, nil
	}
	b, err := Resolve(ctx, d.Name)
	if err != nil {
		return nil, err
	}
	if b.Source == d.Name {
		return d, nil
	}
	if d.Results == nil || d.Results.Best == nil {
		return nil, errors.New("missing verified sample")
	}
	value, ok := d.Results.Best.AsCustom()
	var ref sampleRef
	if !ok || value == nil || value.Box != d.Box || json.Unmarshal([]byte(value.Detail), &ref) != nil ||
		ref.Source != b.Source || ref.Name != d.Name || ref.ID <= 0 || ref.ID == d.ID || ref.Task <= 0 || ctx.GetTaskJob().ID() != ref.Task {
		return nil, errors.New("invalid verified sample")
	}
	task := ctx.GetTasker()
	if task == nil {
		return nil, errors.New("missing tasker")
	}
	source, err := task.GetRecognitionDetail(ref.ID)
	if err != nil || source == nil || !source.Hit || source.Name != ref.Source || source.ID != ref.ID || source.Box != d.Box {
		return nil, errors.New("verified sample unavailable")
	}
	out := *source
	out.Name = d.Name
	return &out, nil
}
