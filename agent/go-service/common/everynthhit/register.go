package everynthhit

import "e7m/agent/go-service/pkg/maaregister"

// Register 注册 EveryNthHit 计数识别与 EveryNthHitReset 复位动作。
func Register() {
	maaregister.Recognition(recognitionName, &EveryNthHit{})
	maaregister.Action(actionName, &EveryNthHitReset{})
}
