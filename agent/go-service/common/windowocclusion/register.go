package windowocclusion

import "e7m/agent/go-service/pkg/maaregister"

// Register registers the window occlusion recognition.
func Register() {
	maaregister.Recognition("WindowOcclusion", &WindowOcclusionRecognition{})
}

// WindowVisible 仅由启动前置程序在自己的 Resource 上注册。
const WindowVisible = "WindowVisible"
