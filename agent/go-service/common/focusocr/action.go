package focusocr

import (
	"encoding/json"
	"fmt"
	"strings"

	"e7m/agent/go-service/pkg/maafocus"
	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

const componentName = "FocusOCRAction"

var _ maa.CustomActionRunner = &Action{}

// Action 优先使用本次命中的 OCR，缺少有效文本时再复拍。
type Action struct{}

type params struct {
	Node  string `json:"node"`
	Focus string `json:"focus"`
}

func (a *Action) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if ctx == nil || arg == nil || ctx.GetTasker() == nil || ctx.GetTasker().GetController() == nil {
		log.Error().Str("component", componentName).Msg("nil context, arg, tasker or controller")
		return false
	}

	var p params
	if err := json.Unmarshal([]byte(arg.CustomActionParam), &p); err != nil {
		log.Error().Err(err).Str("component", componentName).Msg("parse params failed")
		return false
	}
	p.Node = strings.TrimSpace(p.Node)
	if p.Node == "" {
		log.Error().Str("component", componentName).Msg("node is required")
		return false
	}

	read := func(detail *maa.RecognitionDetail) string {
		selected, err := recogtarget.SelectDetail(ctx, p.Node, detail)
		// SDK 的 And 子结果不填 Hit。外层已校验命中，子项按实际 OCR 内容判断。
		if err != nil || selected == nil || selected.Results == nil {
			return ""
		}
		hits := selected.Results.Filtered
		if len(hits) == 0 {
			hits = selected.Results.All
		}
		return firstOCRText(hits)
	}
	text := recogtarget.ActionText(arg, p.Node, read, func() *maa.RecognitionDetail {
		img := recogtarget.FreshImage(ctx.GetTasker())
		if img == nil {
			return nil
		}
		d, err := ctx.RunRecognition(p.Node, img)
		if err != nil {
			log.Error().Err(err).Str("component", componentName).Str("node", p.Node).Msg("recognition failed")
			return nil
		}
		return d
	})
	if text == "" {
		log.Error().Str("component", componentName).Msg("ocr text empty")
		return false
	}
	focus := text
	if f := strings.TrimSpace(p.Focus); f != "" {
		focus = fmt.Sprintf(f, text)
	}
	maafocus.Print(ctx, focus)
	return true
}

func firstOCRText(hits []*maa.RecognitionResult) string {
	for _, hit := range hits {
		if hit == nil {
			continue
		}
		ocr, ok := hit.AsOCR()
		if !ok || ocr == nil {
			continue
		}
		if text := strings.TrimSpace(ocr.Text); text != "" {
			return text
		}
	}
	return ""
}
