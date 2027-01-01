// Adapted from Kangkangnice/epic7-automation, games/epic7/arena.py, shared_text.py and core/matcher.py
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
#include "Refresh.h"

#include <cmath>
#include <cstdlib>
#include <memory>
#include <optional>
#include <string_view>

#include <MaaUtils/ImageIo.h>
#include <MaaUtils/Logger.h>
#include <meojson/json.hpp>

#include "../Common/paths.h"
#include "../utils.h"

namespace arena
{
namespace
{
struct Anchor
{
    cv::Rect region;
    const char* ocr;
    cv::Mat image;
    cv::Scalar lower;
    cv::Scalar upper;
};

bool IsCN()
{
#ifdef _WIN32
    char* buffer = nullptr;
    size_t size = 0;
    if (_dupenv_s(&buffer, &size, "PI_RESOURCE") != 0) {
        return false;
    }
    const std::unique_ptr<char, decltype(&std::free)> value(buffer, &std::free);
    const char* raw = value.get();
#else
    const char* raw = std::getenv("PI_RESOURCE");
#endif
    if (!raw) {
        return false;
    }
    const auto resource = json::parse(raw);
    return resource && resource->contains("name") && resource->at("name").is_string() && resource->at("name").as_string() == "CN";
}

cv::Mat Load(const char* name)
{
    static const bool cn = IsCN();
    if (cn) {
        const auto path = common::InstallPath("resource_client/CN/image/Arena") / name;
        if (std::filesystem::exists(path)) {
            return MAA_NS::imread(path);
        }
    }
    return MAA_NS::imread(common::InstallPath("resource/image/Arena") / name);
}

cv::Mat Mask(const cv::Mat& image, const Anchor& anchor)
{
    cv::Mat hsv, mask;
    cv::cvtColor(image, hsv, cv::COLOR_BGR2HSV);
    cv::inRange(hsv, anchor.lower, anchor.upper, mask);
    return mask;
}

std::optional<cv::Point> Match(const cv::Mat& area, const cv::Mat& pattern, double threshold)
{
    cv::Mat scores;
    cv::matchTemplate(area, pattern, scores, cv::TM_CCOEFF_NORMED);
    double score = 0;
    cv::Point point;
    cv::minMaxLoc(scores, nullptr, &score, nullptr, &point);
    if (!std::isfinite(score) || score < threshold) {
        return std::nullopt;
    }
    return point + cv::Point(pattern.cols / 2, pattern.rows / 2);
}

std::optional<cv::Point> Literal(MaaContext* context, const MaaImageBuffer* image, const char* node)
{
    const auto id = MaaContextRunRecognition(context, node, "{}", image);
    MaaRect box {};
    MaaBool hit = false;
    ScopedStringBuffer detail;
    if (id == MaaInvalidId
        || !MaaTaskerGetRecognitionDetail(MaaContextGetTasker(context), id, nullptr, nullptr, &hit, &box, detail.Get(), nullptr, nullptr)
        || !hit) {
        return std::nullopt;
    }
    const auto data = json::parse(MaaStringBufferGet(detail.Get()));
    if (!data || !data->contains("filtered") || !data->at("filtered").is_array() || data->at("filtered").as_array().size() != 1) {
        return std::nullopt;
    }
    return cv::Point(box.x + box.width / 2, box.y + box.height / 2);
}

std::optional<cv::Point> Direct(const cv::Mat& frame, const Anchor& anchor)
{
    const auto point = Match(Mask(frame(anchor.region), anchor), Mask(anchor.image, anchor), 0.90);
    if (!point) {
        return std::nullopt;
    }
    return *point + anchor.region.tl();
}

// 低通模板与限区完整文字的位置必须一致。
std::optional<cv::Point> Compensate(MaaContext* context, const MaaImageBuffer* image, const cv::Mat& frame, const Anchor& anchor)
{
    const auto area = frame(anchor.region);
    const auto& pattern = anchor.image;
    constexpr double sigma = 2.0 * 720 / 1080;
    cv::Mat smooth;
    cv::GaussianBlur(area, smooth, {}, sigma);
    std::optional<cv::Point> text;
    for (double scale : { 1.0, 1.01, 1.02, 1.03, 0.99, 0.98 }) {
        cv::Mat resized;
        cv::resize(pattern, resized, {}, scale, scale, scale < 1 ? cv::INTER_AREA : cv::INTER_CUBIC);
        cv::GaussianBlur(resized, resized, {}, sigma);
        const auto local = Match(smooth, resized, 0.80);
        if (!local) {
            continue;
        }
        if (!text) {
            text = Literal(context, image, anchor.ocr);
            if (!text) {
                break;
            }
        }
        const auto center = *local + anchor.region.tl();
        if (2 * std::abs(center.x - text->x) <= pattern.cols && 2 * std::abs(center.y - text->y) <= pattern.rows) {
            return center;
        }
    }
    return std::nullopt;
}

bool Enabled(const cv::Mat& frame, cv::Point center)
{
    const cv::Rect strip(center.x - 30, center.y + 11, 60, 16);
    cv::Mat hsv, green;
    cv::cvtColor(frame(strip), hsv, cv::COLOR_BGR2HSV);
    cv::inRange(hsv, cv::Scalar(35, 70, 100), cv::Scalar(100, 255, 255), green);
    return cv::countNonZero(green) * 4 >= strip.area();
}
} // namespace

MaaBool MAA_CALL RecognizeRefresh(
    MaaContext* context,
    MaaTaskId,
    const char*,
    const char* custom_recognition_name,
    const char*,
    const MaaImageBuffer* image,
    const MaaRect*,
    void*,
    MaaRect* out_box,
    MaaStringBuffer* out_detail)
{
    if (!context || !image || !out_box || !custom_recognition_name) {
        return false;
    }
    try {
        const auto frame = to_mat(image);
        if (frame.size() != cv::Size(1280, 720) || frame.type() != CV_8UC3) {
            return false;
        }
        static const Anchor title { { 467, 165, 366, 107 },
                                    "__ArenaRefreshTitleText",
                                    Load("RefreshTitle.png"),
                                    { 0, 0, 140 },
                                    { 179, 110, 255 } };
        static const Anchor confirm { { 700, 432, 267, 120 },
                                      "__ArenaRefreshOKText",
                                      Load("RefreshOK.png"),
                                      { 0, 0, 140 },
                                      { 179, 110, 255 } };
        static const Anchor offer { { 567, 432, 233, 120 }, "__ArenaRefreshFreeText", Load("Free.png"), { 15, 80, 100 }, { 45, 255, 255 } };
        if (title.image.empty() || confirm.image.empty() || offer.image.empty()) {
            LogError << "Missing arena refresh template";
            return false;
        }
        const std::string_view name(custom_recognition_name);
        // 上游的共享标题只用于否决背景列表，不能据此确认报价。
        if (name == "ArenaRefreshTitle") {
            constexpr double sigma = 2.0 * 720 / 1080;
            cv::Mat area, pattern;
            cv::GaussianBlur(frame(title.region), area, {}, sigma);
            cv::GaussianBlur(title.image, pattern, {}, sigma);
            const auto center = Match(area, pattern, 0.80);
            if (!center) {
                return false;
            }
            const auto point = *center + title.region.tl();
            *out_box = { point.x - pattern.cols / 2, point.y - pattern.rows / 2, pattern.cols, pattern.rows };
            if (out_detail) {
                MaaStringBufferSet(out_detail, "{}");
            }
            return true;
        }
        const auto heading = Direct(frame, title);
        const auto text = [&](const Anchor& anchor) {
            return Compensate(context, image, frame, anchor);
        };
        if (!heading && !text(title)) {
            return false;
        }
        auto button = Direct(frame, confirm);
        if (name == "ArenaRefreshFree") {
            // 主模板三项直接通过。走补偿时整组改用文字证据。
            if (!heading || !button || !Direct(frame, offer)) {
                if ((heading && !text(title)) || !text(offer)) {
                    return false;
                }
                button = text(confirm);
                if (!button || !Enabled(frame, *button)) {
                    return false;
                }
            }
        }
        else {
            if (name == "ArenaRefreshGold" && (Direct(frame, offer) || text(offer))) {
                return false;
            }
            if (!button) {
                button = text(confirm);
            }
            if (!button || (name == "ArenaRefreshGold" && !Enabled(frame, *button))) {
                return false;
            }
        }
        const auto size = confirm.image.size();
        *out_box = { button->x - size.width / 2, button->y - size.height / 2, size.width, size.height };
        if (out_detail) {
            MaaStringBufferSet(out_detail, "{}");
        }
        return true;
    }
    catch (const std::exception& error) {
        LogError << "Arena refresh recognition failed" << error.what();
        return false;
    }
}
} // namespace arena
