#include "ShopGrid.h"

#include <algorithm>
#include <cmath>
#include <exception>

#include <MaaUtils/Logger.h>
#include <MaaUtils/NoWarningCV.hpp>

#include "../utils.h"

namespace shopgrid
{
namespace
{
// 参考 MaaEnd bd22e81 IconRecognition 的结构投影与网格拟合。
// 一般、竞技场共用横向滚动的两排矩形卡。1280×720 下行位置固定，列起点逐帧重算。
constexpr int kShelfLeft = 302;
constexpr int kFirstRow = 154;
constexpr int kRowPitch = 245;
constexpr int kColumnPitch = 202;
constexpr int kCardWidth = 188;
constexpr int kCardHeight = 231;
// 第五列中心在 x=1209，右边框被截断时仍有 140 像素的完整标题和按钮文字区。
constexpr int kContentWidth = 140;
constexpr int kTitleHeight = 34;
constexpr int kTitleTolerance = 14;
constexpr float kMinContrast = 24;

// 左边框由暗到亮，右边框相反。两像素差分覆盖抗锯齿，取较弱一边抑制图标纹理。
float border_score(const cv::Mat& projection, int left)
{
    const auto* values = projection.ptr<float>();
    const int right = left + kCardWidth;
    const float rise = values[left + 1] - values[left - 1];
    const float fall = values[right - 1] - values[right + 1];
    return std::min(rise, fall);
}

int fit_columns(const cv::Mat& row)
{
    cv::Mat projection;
    cv::reduce(row, projection, 0, cv::REDUCE_AVG, CV_32F);
    int best = -1;
    float best_score = 0;
    for (int origin = kShelfLeft; origin < kShelfLeft + kColumnPitch; ++origin) {
        int support = 0;
        float score = 0;
        for (int x = origin; x + kCardWidth + 1 < row.cols; x += kColumnPitch) {
            const float contrast = border_score(projection, x);
            if (contrast >= kMinContrast) {
                ++support;
                score += contrast;
            }
        }
        if (support >= 2 && score > best_score) {
            best = origin;
            best_score = score;
        }
    }
    return best;
}

cv::Rect find_cell(const cv::Mat& image, const cv::Rect& title)
{
    if (image.size() != cv::Size(1280, 720) || title.empty() || title.x < kShelfLeft || title.width > kCardWidth) {
        return {};
    }
    const int center_y = title.y + title.height / 2;
    const int top = center_y < kFirstRow + kRowPitch ? kFirstRow : kFirstRow + kRowPitch;
    if (center_y < top || center_y >= top + kTitleHeight) {
        return {};
    }
    cv::Mat gray;
    cv::cvtColor(image.rowRange(top, top + kCardHeight), gray, cv::COLOR_BGR2GRAY);
    const int origin = fit_columns(gray);
    if (origin < 0) {
        return {};
    }

    // 两端可以只露出部分边框，但内容区必须完整可见，并且本格有顶边。
    const int title_x = title.x + title.width / 2;
    for (int x = origin - kColumnPitch; x < image.cols; x += kColumnPitch) {
        const int center = x + kCardWidth / 2;
        const int left = center - kContentWidth / 2;
        if (std::abs(title_x - center) > kTitleTolerance || left < kShelfLeft || left + kContentWidth > image.cols) {
            continue;
        }
        const auto band = image.colRange(left, left + kContentWidth);
        const double edge = cv::mean(band.row(top + 1))[1] - cv::mean(band.row(top - 2))[1];
        if (edge >= kMinContrast) {
            return { left, top, kContentWidth, kCardHeight };
        }
    }
    return {};
}
} // namespace

MaaBool MAA_CALL Recognize(
    MaaContext*,
    MaaTaskId,
    const char*,
    const char*,
    const char*,
    const MaaImageBuffer* image,
    const MaaRect* roi,
    void*,
    MaaRect* out_box,
    MaaStringBuffer* out_detail)
{
    if (!image || !roi || !out_box) {
        return false;
    }
    try {
        const auto cell = find_cell(to_mat(image), { roi->x, roi->y, roi->width, roi->height });
        if (cell.empty()) {
            return false;
        }
        *out_box = { cell.x, cell.y, cell.width, cell.height };
        if (out_detail) {
            MaaStringBufferSet(out_detail, "{}");
        }
        return true;
    }
    catch (const std::exception& error) {
        LogError << "ShopGrid recognition failed" << error.what();
        return false;
    }
}

} // namespace shopgrid
