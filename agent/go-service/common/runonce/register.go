package runonce

import "e7m/agent/go-service/pkg/maaregister"

// Register 注册 RunOnce 识别与 RunOnceReset 重置动作。
func Register() {
	maaregister.Recognition(recognitionName, &RunOnce{})
	maaregister.Action(actionName, &RunOnceReset{})
}
