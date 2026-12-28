package recogtarget

import maa "github.com/MaaXYZ/maa-framework-go/v4"

// ActionText 仅供当前动作展示文本。不得用于点击授权或跨操作复用。
func ActionText(arg *maa.CustomActionArg, node string, read func(*maa.RecognitionDetail) string, fresh func() *maa.RecognitionDetail) string {
	if arg != nil && node != "" && arg.CurrentTaskName == node {
		if d := arg.RecognitionDetail; d != nil && d.Hit && d.Name == node {
			if text := read(d); text != "" {
				return text
			}
		}
	}
	if d := fresh(); d != nil && d.Hit && d.Name == node {
		return read(d)
	}
	return ""
}
