package listcomplete

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Recognition("ListCompleteRecognition", &Recognition{})
	maaregister.Recognition("ScrollbarRecognition", &ScrollbarRecognition{})
	maaregister.Recognition("ScrollbarCompleteRecognition", &ScrollbarCompleteRecognition{})
}
