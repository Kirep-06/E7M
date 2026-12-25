package notmatched

import (
	"encoding/json"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

var _ maa.CustomRecognitionRunner = &Recognition{}

// Recognition 用于 And/Or 子条件。框架的子识别不继承节点的 inverse。
type Recognition struct{}

func (*Recognition) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	var p struct {
		Node string `json:"node"`
	}
	if err := json.Unmarshal([]byte(arg.CustomRecognitionParam), &p); err != nil || p.Node == "" || p.Node == arg.CurrentTaskName {
		log.Error().Err(err).Str("node", p.Node).Msg("invalid NotMatched node")
		return nil, false
	}
	result, err := ctx.RunRecognition(p.Node, arg.Img)
	if err != nil || result == nil {
		log.Error().Err(err).Str("node", p.Node).Msg("NotMatched recognition failed")
		return nil, false
	}
	if result.Hit {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: arg.Roi}, true
}
