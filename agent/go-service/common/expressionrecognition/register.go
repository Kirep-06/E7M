package expressionrecognition

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Recognition("ExpressionRecognition", &Recognition{})
}
