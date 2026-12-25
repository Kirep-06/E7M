package taskfail

import maa "github.com/MaaXYZ/maa-framework-go/v4"

// Register 注册任务失败反馈提示。
func Register() {
	maa.AgentServerAddTaskerSink(&Sink{})
}
