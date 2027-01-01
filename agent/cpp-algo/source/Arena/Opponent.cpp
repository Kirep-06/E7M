// Adapted from Kangkangnice/epic7-automation, games/epic7/arena.py, opponent_availability
// https://github.com/Kangkangnice/epic7-automation/tree/59b4f0c35e58b1d09492da4a22d38f1fe5bceeba
/*
MIT License

Copyright (c) 2026 Kangkangnice

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
*/
#include "Opponent.h"

#include <exception>
#include <string_view>

#include <MaaUtils/Logger.h>
#include <MaaUtils/NoWarningCV.hpp>

#include "../utils.h"

namespace arena
{

MaaBool MAA_CALL Recognize(
    MaaContext*,
    MaaTaskId,
    const char*,
    const char* custom_recognition_name,
    const char*,
    const MaaImageBuffer* image,
    const MaaRect* roi,
    void*,
    MaaRect* out_box,
    MaaStringBuffer* out_detail)
{
    if (!image || !roi || !out_box || !custom_recognition_name) {
        return false;
    }
    try {
        const auto frame = to_mat(image);
        const cv::Rect region(roi->x, roi->y, roi->width, roi->height);
        if (frame.size() != cv::Size(1280, 720) || frame.type() != CV_8UC3 || region.empty()
            || (region & cv::Rect(0, 0, frame.cols, frame.rows)) != region) {
            return false;
        }

        // OpenCV 8 位 HSV 的红色跨越色相两端。两个区间互斥，先合计再判断占比。
        // 脱敏截图以纯绿覆盖昵称，遮挡像素不参与占比，整块被遮挡时保持未知。
        cv::Mat mask;
        const cv::Scalar privacy(0, 255, 0);
        cv::inRange(frame(region), privacy, privacy, mask);
        const int visible = region.area() - cv::countNonZero(mask);
        if (visible == 0) {
            return false;
        }

        cv::Mat hsv, low, high;
        cv::cvtColor(frame(region), hsv, cv::COLOR_BGR2HSV);
        cv::inRange(hsv, cv::Scalar(0, 60, 35), cv::Scalar(10, 255, 255), low);
        cv::inRange(hsv, cv::Scalar(170, 60, 35), cv::Scalar(179, 255, 255), high);
        const int red = cv::countNonZero(low) + cv::countNonZero(high);
        const std::string_view name(custom_recognition_name);
        // 5% 和 50% 之间为未知，两种节点均不命中。
        if (!((name == "ArenaOpponentRed" && red * 2 >= visible)
              || (name == "ArenaOpponentAvailable" && red * 20 <= visible))) {
            return false;
        }
        *out_box = *roi;
        if (out_detail) {
            MaaStringBufferSet(out_detail, "{}");
        }
        return true;
    }
    catch (const std::exception& error) {
        LogError << "Arena opponent recognition failed" << error.what();
        return false;
    }
}

} // namespace arena
