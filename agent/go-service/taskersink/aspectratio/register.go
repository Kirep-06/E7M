package aspectratio

import maa "github.com/MaaXYZ/maa-framework-go/v4"

// Register 在任务开始前检查触控设备的原始分辨率。
func Register() {
	maa.AgentServerAddTaskerSink(&AspectRatioChecker{})
}
