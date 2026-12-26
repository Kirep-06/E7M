package controllername

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Recognition("IsWin32FrontController", &IsWin32FrontControllerRecognition{})
}
