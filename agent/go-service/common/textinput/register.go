package textinput

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Action("TextInputInitAction", &InitAction{})
	maaregister.Action("TextInputAction", &InputAction{})
	maaregister.Recognition("TextInputExhaustedRecognition", &ExhaustedRecognition{})
}
