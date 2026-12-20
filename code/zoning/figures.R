# 出图。由 python -m zoning 调用：Rscript --vanilla zoning/figures.R <参数.json>
#
# 参数 JSON：tables（结果表目录）、stations（站点—城市表）、basemap（china_basemap.gpkg）、
# regions（policy_regions.csv）、out（图的输出目录）、pm25（old/transition/final）、period（如 2023—2025）、
# counts（技术路线图里的数字：air_stations、met_stations、models、cities、years）。
# plotkit（公用部件 plotkit.R 的路径）。版式、字体和保存方式见 plotkit.R。
#
# 配色：排放档用单一红色的深浅；分类用 NPG 的红、藏青、青、浅橙，"无问题"一律浅灰，无数据为白色。
# 配色的色盲区分度已用 dataviz 的校验脚本检查过。

cfg <- jsonlite::fromJSON(commandArgs(trailingOnly = TRUE)[1])
source(cfg$plotkit, encoding = "UTF-8")   # 配色、版式、底图和地图部件，见 plotkit.R

read_table <- function(name) {
  read.csv(file.path(cfg$tables, name), fileEncoding = "UTF-8-BOM", check.names = FALSE,
           stringsAsFactors = FALSE, na.strings = c("", "NA"))
}

# ---------- 数据 ----------

pm <- read_table("pm_tiers.csv")
pm <- pm[pm$污染物 == "PM25", ]
cities <- read_table("policy_cities.csv")
cities <- merge(cities, lookup, by = c("省份", "城市"), all.x = TRUE)
if (anyNA(cities$区划代码)) stop("有城市没有对应的地级面：", paste(cities$城市[is.na(cities$区划代码)], collapse = "、"))
by_code <- function(column) setNames(cities[[column]], cities$区划代码)
lim <- cfg$pm25
period <- cfg$period

# ---------- 图 1：城市双基线散点 ----------
# 横轴去气象基线定排放档，纵轴原始基线定管控方式。南疆 3 个城市的去气象基线（63—82）远高于其他城市，
# 放进右侧断开的窄栏（刻度压缩），主图横轴只到 50，其余城市才能铺开。档界的名称写在线旁的空白处。

SHORT_NAMES <- c("喀什地区" = "喀什", "阿克苏地区" = "阿克苏")

fig_scatter <- function(family) {
  t <- pm[pm$空间尺度 == "城市" & !is.na(pm$去气象基线) & !is.na(pm$原始基线), ]
  levels <- c(names(TIER), "无法分类")
  t$排放档 <- factor(ifelse(t$排放档 %in% names(TIER), t$排放档, "无法分类"), levels = levels)
  cut <- 50
  near <- t[t$去气象基线 <= cut, ]
  far <- t[t$去气象基线 > cut, ]
  far$名称 <- ifelse(far$区域名称 %in% names(SHORT_NAMES), SHORT_NAMES[far$区域名称], far$区域名称)
  ymax <- ceiling(max(t$原始基线) / 5) * 5
  # 原始基线超过过渡值的城市（南疆以外）加黑圈，名单写在 1:1 线左侧的空白处，按去气象基线从低到高排
  hot <- near[near$原始基线 > lim$transition, ]
  hot <- hot[order(hot$去气象基线), ]
  note <- paste0("原始基线高于过渡值的城市
", paste(hot$区域名称, collapse = " "))
  note_xy <- c(19, 43.5)
  legend_labels <- with_counts(levels, t$排放档)
  dots <- function(d) geom_point(aes(fill = 排放档, colour = 排放档), d, shape = 21, stroke = 0.2, size = 1.4)
  scales <- list(
    scale_fill_manual(values = c(TIER, "无法分类" = "white"), labels = legend_labels, name = "排放档（城市数）",
                      drop = FALSE),
    scale_colour_manual(values = c(setNames(rep("white", length(TIER)), names(TIER)), "无法分类" = INK2),
                        labels = legend_labels, name = "排放档（城市数）", drop = FALSE))
  # 档界线只画在 1:1 线以下（原始基线不会高于去气象基线），左上角留给图例和名单
  h <- c(lim$final, lim$transition)
  v <- c(lim$final, lim$transition, lim$old)
  rule <- function(x, xend, y, yend) annotate("segment", x = x, xend = xend, y = y, yend = yend, colour = RULE,
                                              linewidth = 0.25, linetype = "22")
  slash <- function(x, dx, dy) annotate("segment", x = x - dx, xend = x + dx, y = -dy, yend = dy,
                                        colour = INK, linewidth = 0.3)
  a <- ggplot(near, aes(去气象基线, 原始基线)) +
    geom_abline(slope = 1, intercept = 0, colour = INK2, linewidth = 0.25) +
    rule(v, v, 0, v) +
    rule(h, cut, h, h) +
    annotate("text", x = v, y = 0.8,
             label = paste(c("最终值", "过渡值", "旧标准"), c(lim$final, lim$transition, lim$old)),
             angle = 90, hjust = 0, vjust = -0.45, size = 5 / PT, colour = INK2, family = family) +
    annotate("text", x = cut - 1.5, y = cut - 0.5, label = "1:1", hjust = 1, size = 5 / PT, colour = INK2,
             family = family) +
    annotate("segment", x = 33, y = note_xy[2] - 2.4, xend = mean(range(hot$去气象基线)), yend = max(hot$原始基线) + 1,
             colour = INK2, linewidth = 0.2) +
    annotate("text", x = note_xy[1], y = note_xy[2], label = note, hjust = 0, vjust = 0.5, lineheight = 1.15,
             size = 5.5 / PT, colour = INK, family = family) +
    dots(near) +
    geom_point(data = hot, shape = 21, fill = NA, colour = INK, stroke = 0.35, size = 1.9) +
    slash(cut, 0.3, 0.75) +
    scales +
    scale_x_continuous(breaks = seq(0, cut - 10, 10)) +
    scale_y_continuous(breaks = seq(0, ymax, 10)) +
    coord_cartesian(xlim = c(0, cut), ylim = c(0, ymax), expand = FALSE, clip = "off") +
    labs(x = "去气象基线（µg/m³）", y = "原始基线（µg/m³）") +
    theme_np(family) +
    theme(legend.position = "inside", legend.position.inside = c(0.015, 0.995), legend.justification = c(0, 1),
          plot.margin = margin(1.5, 0.6, 1.5, 1.5, "mm"))
  b <- ggplot(far, aes(去气象基线, 原始基线)) +
    rule(58, 86, h, h) +
    annotate("text", x = 85.5, y = h, label = paste(c("最终值", "过渡值"), h), hjust = 1, vjust = -0.45,
             size = 5 / PT, colour = INK2, family = family) +
    dots(far) +
    geom_text(aes(label = 名称, vjust = ifelse(名称 == "克州", 1.9, -0.9)), far, size = 5.5 / PT,
              family = family, colour = INK) +
    slash(58, 0.55, 0.75) +
    scales +
    scale_x_continuous(breaks = c(70, 80)) +
    scale_y_continuous(breaks = seq(0, ymax, 10)) +
    coord_cartesian(xlim = c(58, 86), ylim = c(0, ymax), expand = FALSE, clip = "off") +
    labs(x = NULL, y = NULL) +
    theme_np(family) +
    theme(legend.position = "none", axis.line.y = element_blank(), axis.text.y = element_blank(),
          axis.ticks.y = element_blank(), plot.margin = margin(1.5, 2, 1.5, 0.8, "mm"))
  a + b + plot_layout(widths = c(50, 13))
}

# ---------- 图 2：各省三值点图，按排放档分组 ----------

fig_province <- function(family) {
  t <- pm[pm$空间尺度 == "省级" & pm$权重 == "城市等权" & !is.na(pm$去气象基线), ]
  t <- t[order(t$去气象基线), ]
  t$省份 <- factor(t$省份, levels = t$省份)
  t$排放档 <- factor(t$排放档, levels = names(TIER))
  series <- c("原始基线" = NPG[["cyan"]], "去气象基线" = NPG[["red"]], "观测年均" = NPG[["navy"]])
  shapes <- c("原始基线" = 21, "去气象基线" = 22, "观测年均" = 23)
  long <- do.call(rbind, lapply(names(series), function(s)
    data.frame(省份 = t$省份, 排放档 = t$排放档, 量 = s, 值 = t[[s]])))
  long$量 <- factor(long$量, levels = names(series))
  long <- long[order(match(long$量, c("观测年均", "原始基线", "去气象基线"))), ]   # 去气象基线最后画，压在最上面
  span <- data.frame(省份 = t$省份, 排放档 = t$排放档,
                     lo = pmin(t$原始基线, t$去气象基线, t$观测年均, na.rm = TRUE),
                     hi = pmax(t$原始基线, t$去气象基线, t$观测年均, na.rm = TRUE))
  ggplot() +
    geom_vline(xintercept = c(lim$final, lim$transition, lim$old), colour = RULE, linewidth = 0.25) +
    geom_segment(aes(x = lo, xend = hi, y = 省份, yend = 省份), span, colour = HAIR, linewidth = 0.6) +
    geom_point(aes(值, 省份, fill = 量, shape = 量), long, colour = "white", stroke = 0.15, size = 1.5) +
    facet_grid(排放档 ~ ., scales = "free_y", space = "free_y", switch = "y") +
    scale_fill_manual(values = series, name = NULL) + scale_shape_manual(values = shapes, name = NULL) +
    scale_x_continuous(limits = c(0, ceiling(max(long$值, na.rm = TRUE) / 5) * 5), expand = c(0, 0),
                       breaks = c(0, 10, 20, lim$final, lim$transition, lim$old, 40)) +
    labs(x = "PM2.5（µg/m³）", y = NULL) +
    theme_np(family) +
    theme(axis.line.y = element_blank(), axis.ticks.y = element_blank(),
          strip.placement = "outside", strip.text.y.left = element_text(angle = 0, size = 6.5, hjust = 1),
          panel.spacing.y = unit(1.2, "mm"), legend.position = "top", legend.justification = c(0, 1),
          legend.margin = margin(0, 0, 0, 0), legend.box.spacing = unit(1, "mm"))
}

# ---------- 图 3—5：分布图 ----------

fig_tiers <- function(family) {
  china_map(fill_layer(by_code("PM25排放档"), TIER, "PM2.5 排放档（城市数）", family), family)
}

fig_synergy <- function(family) {
  china_map(fill_layer(by_code("协同分区"), SYNERGY, "协同分区（城市数）", family), family)
}

# 论文正文用：排放档（a）和协同分区（b）左右并排，各占一栏宽，图例放在图下方
fig_tier_synergy <- function(family) {
  panel <- function(column, palette, title) {
    wrap_elements(full = china_map(fill_layer(by_code(column), palette, title, family, nrow = 2), family,
                                   legend = "bottom"))
  }
  panel("PM25排放档", TIER, "PM2.5 排放档（城市数）") + panel("协同分区", SYNERGY, "协同分区（城市数）") +
    plot_annotation(tag_levels = "a") &
    theme(plot.tag = element_text(size = 8, face = "bold", family = family, colour = INK))
}

region_outlines <- function() {
  regions <- read.csv(cfg$regions, fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE)
  regions <- merge(regions, lookup, by = c("省份", "城市"))
  pref <- basemap$prefecture
  parts <- split(regions$区划代码, regions$区域)
  # 合并后外扩再内缩 2 km，抹掉相邻地级面化简后留下的细缝，只留区域外轮廓
  geoms <- lapply(parts, function(codes)
    st_buffer(st_buffer(st_union(pref[pref$区划代码 %in% codes, ]), 2000), -2000))
  out <- st_sf(区域 = names(parts), geometry = st_sfc(do.call(c, geoms), crs = st_crs(pref)))
  out$类型 <- regions$类型[match(out$区域, regions$区域)]
  out
}

fig_policy <- function(family) {
  shapes <- region_outlines()
  shapes$类型 <- factor(shapes$类型, levels = c("重点区域", "指导区域", "先行示范区"))
  labels <- st_point_on_surface(st_geometry(shapes))
  labels <- st_sf(区域 = shapes$区域, geometry = labels)
  labels <- cbind(st_drop_geometry(labels), st_coordinates(labels))
  extra <- list(
    geom_sf(data = shapes, aes(linetype = 类型), fill = NA, colour = INK, linewidth = 0.42),
    scale_linetype_manual(values = c("重点区域" = "solid", "指导区域" = "22", "先行示范区" = "12"),
                          name = "国家政策区域", guide = guide_legend(override.aes = list(linewidth = 0.4))),
    geom_text_repel(aes(X, Y, label = 区域), labels, size = 5.5 / PT, family = family, colour = INK,
                    bg.color = "white", bg.r = 0.12, segment.size = 0.2, segment.colour = INK,
                    min.segment.length = 0.2, box.padding = 0.4, force = 2, seed = 3))
  china_map(fill_layer(by_code("对照结论"), POLICY, "对照结论（城市数）", family), family, extra) +
    plot_layout() & theme(legend.box = "horizontal", legend.box.just = "bottom")
}

# ---------- 图 6、7：区域差异化分析 ----------
# 行为 regional.py 的分组，按"十五五"分区排列；* 表示该分组没有区域级基线，区域值取城市均值。

FRAME <- c("重点区域", "对标重点区域", "先行区", "其他")

region_rows <- function() {
  t <- read_table("region_profile.csv")
  t$框架 <- factor(ifelse(t$十五五类型 %in% FRAME, t$十五五类型, "其他"), levels = FRAME)
  t$标签 <- ifelse(t$区域值口径 == "城市均值", paste0(t$分组, "*"), t$分组)
  t$标签 <- factor(t$标签, levels = rev(t$标签))
  t
}

region_axis <- function(family, show_labels = TRUE) {
  theme_np(family) + theme(
    axis.line.y = element_blank(), axis.ticks.y = element_blank(),
    axis.text.y = if (show_labels) element_text(size = 6, colour = INK) else element_blank(),
    strip.placement = "outside",
    strip.text.y.left = if (show_labels) element_text(angle = 0, size = 6.5, hjust = 1) else element_blank(),
    panel.spacing.y = unit(1.2, "mm"), legend.position = "top", legend.justification = c(0, 1),
    legend.margin = margin(0, 0, 0, 0), legend.box.spacing = unit(1, "mm"))
}

fig_region_profile <- function(family) {
  t <- region_rows()
  series <- c("原始基线" = NPG[["cyan"]], "去气象基线" = NPG[["red"]], "观测年均" = NPG[["navy"]])
  shapes <- c("原始基线" = 21, "去气象基线" = 22, "观测年均" = 23)
  long <- do.call(rbind, lapply(names(series), function(s)
    data.frame(标签 = t$标签, 框架 = t$框架, 量 = s, 值 = t[[s]])))
  long$量 <- factor(long$量, levels = names(series))
  long <- long[order(match(long$量, c("观测年均", "原始基线", "去气象基线"))), ]
  span <- data.frame(标签 = t$标签, 框架 = t$框架, lo = pmin(t$原始基线, t$去气象基线, t$观测年均),
                     hi = pmax(t$原始基线, t$去气象基线, t$观测年均))
  a <- ggplot() +
    geom_vline(xintercept = c(lim$final, lim$transition, lim$old), colour = RULE, linewidth = 0.25) +
    geom_segment(aes(x = lo, xend = hi, y = 标签, yend = 标签), span, colour = HAIR, linewidth = 0.6) +
    geom_point(aes(值, 标签, fill = 量, shape = 量), long, colour = "white", stroke = 0.15, size = 1.6) +
    facet_grid(框架 ~ ., scales = "free_y", space = "free_y", switch = "y") +
    scale_fill_manual(values = series, name = NULL) + scale_shape_manual(values = shapes, name = NULL) +
    scale_x_continuous(limits = c(0, 45), expand = c(0, 0), breaks = c(0, 10, 20, lim$final, lim$transition, lim$old)) +
    labs(x = "PM2.5（µg/m³）", y = NULL) + region_axis(family)

  tiers <- c(names(TIER), "无法分类")
  fills <- c(TIER, "无法分类" = NODATA)
  bars <- do.call(rbind, lapply(tiers, function(k)
    data.frame(标签 = t$标签, 框架 = t$框架, 档 = k, 占比 = t[[k]] / t$城市数)))   # 先算占比，坐标范围不会截掉计数
  bars$档 <- factor(bars$档, levels = tiers)
  totals <- data.frame(标签 = t$标签, 框架 = t$框架, n = t$城市数)
  b <- ggplot() +
    geom_col(aes(1, 标签), totals, fill = NA, colour = RULE, linewidth = 0.2, width = 0.7) +
    geom_col(aes(占比, 标签, fill = 档), bars, position = position_stack(reverse = TRUE),
             colour = "white", linewidth = 0.15, width = 0.7) +
    geom_text(aes(1.02, 标签, label = n), totals, hjust = 0, size = 5.5 / PT, family = family, colour = INK2) +
    facet_grid(框架 ~ ., scales = "free_y", space = "free_y", switch = "y") +
    scale_fill_manual(values = fills, name = "城市排放档", drop = FALSE,
                      guide = guide_legend(nrow = 1, override.aes = list(colour = RULE, linewidth = 0.15))) +
    scale_x_continuous(labels = function(x) paste0(x * 100, "%"), breaks = c(0, 0.5, 1),
                       limits = c(0, 1.12), expand = c(0, 0)) +
    labs(x = "城市占比", y = NULL) + region_axis(family, show_labels = FALSE) +
    theme(legend.key.spacing.x = unit(0.6, "mm"), legend.text = element_text(size = 5.5, colour = INK))
  a + b + plot_layout(widths = c(1.15, 1))
}

fig_region_monthly <- function(family) {
  t <- region_rows()
  m <- read_table("region_monthly.csv")
  m <- merge(m[m$污染物 %in% c("PM25", "O3"), ], t[c("分组", "标签", "框架")], by = "分组")
  panel <- function(pol, high, title) {
    d <- m[m$污染物 == pol, ]
    d$月 <- factor(d$月, levels = 1:12)
    d$文字 <- ifelse(d$超标率_pct >= 5, sprintf("%.0f", d$超标率_pct), "")
    top <- max(d$超标率_pct, na.rm = TRUE)
    ggplot(d, aes(月, 标签)) +
      geom_tile(aes(fill = 超标率_pct), colour = "white", linewidth = 0.25) +
      geom_text(aes(label = 文字, colour = 超标率_pct > top * 0.55), size = 5 / PT, family = family) +
      facet_grid(框架 ~ ., scales = "free_y", space = "free_y", switch = "y") +
      scale_fill_gradient(low = "#FFFFFF", high = high, limits = c(0, top), name = title,
                          guide = guide_colourbar(barwidth = unit(22, "mm"), barheight = unit(1.8, "mm"),
                                                  title.position = "left", title.vjust = 1)) +
      scale_colour_manual(values = c("FALSE" = INK, "TRUE" = "white"), guide = "none") +
      scale_x_discrete(expand = c(0, 0)) + scale_y_discrete(expand = c(0, 0)) +
      labs(x = "月份", y = NULL)
  }
  a <- panel("PM25", TIER[["一级"]], "PM2.5 日均 > 60 的城市日占比（%）") + region_axis(family)
  b <- panel("O3", NPG[["navy"]], "O3 日最大 8 小时 > 160 的城市日占比（%）") + region_axis(family, show_labels = FALSE)
  a + b + plot_layout(widths = c(1, 1))
}

# ---------- 图 0：技术路线 ----------
# 坐标单位为毫米（画布 183 × 109），框和箭头直接按版面位置摆放。数字来自参数 counts，不在图里手写。

tint <- function(col, k = 0.12) {
  rgb(t(col2rgb(col) * k + 255 * (1 - k)), maxColorValue = 255)
}

fig_workflow <- function(family) {
  n <- cfg$counts
  num <- function(x) format(as.numeric(x), big.mark = ",", scientific = FALSE)
  W <- 183; H <- 109
  row <- c(A = 102, B = 82.5, C = 63, D = 43.5, E = 25.25, F = 7)          # 各行中心
  high <- c(A = 11.5, B = 11.5, C = 11.5, D = 11.5, E = 9, F = 11.5)       # 各行框高，行间留 8 mm 放箭头
  box <- function(r, x0, x1, title, body, kind = "plain")
    data.frame(row = r, x0 = x0, x1 = x1, y0 = row[[r]] - high[[r]] / 2, y1 = row[[r]] + high[[r]] / 2,
               title = title, body = body, kind = kind)
  boxes <- rbind(
    box("A", 17, 97, "空气质量监测数据",
        sprintf("%s 个固定站，%s 年\nSO2、NO2、CO、PM10、PM2.5、O3 逐时值", num(n$air_stations), n$years), "data"),
    box("A", 103, 181, "地面气象观测数据",
        sprintf("%s 个站，逐日值\n气温、气压、相对湿度、风速、风向", num(n$met_stations)), "data"),
    box("B", 17, 117, "质控与配对", "剔除异常小时值，按国标判定站日有效\n每个空气站匹配同省最近的气象站"),
    box("B", 125, 181, "逐站逐年随机森林去气象",
        sprintf("%s 个模型\n气象和季节变量重抽样 300 次", num(n$models))),
    box("C", 17, 61, "观测评价值", "年均和评价百分位数\n按 HJ 663—2026", "obs"),
    box("C", 69, 117, "原始基线", "观测日值 → 累积频率拐点\n\u201c底子\u201d：最干净日子的水平", "raw"),
    box("C", 125, 181, "去气象基线", "去气象日值 → 累积频率拐点\n\u201c排放水平\u201d：天气正常时的水平", "dw"),
    box("D", 17, 61, "O3 状态", "第 90 百分位对照 160\n超标 / 波动超标 / 达标"),
    box("D", 69, 117, "底子档", "原始基线对照 30、25\n时段型 / 常年型 / 难达标"),
    box("D", 125, 181, "排放档", "去气象基线对照 35、30、25\n一级 / 二级 / 三级；关注、达标另看观测值"),
    box("E", 17, 181, sprintf("%s 个城市的 PM2.5 管控类型与 PM2.5\u2013O3 协同分区", num(n$cities)),
        "排放档 · 底子档 → 抓时段还是全年削减；排放档 × O3 状态 → 协同管控区 / PM2.5 主导区 / O3 主导区 / 巩固区",
        "zone"),
    box("F", 17, 55, "对照国家重点区域", "2023 年行动计划\n\u201c十五五\u201d分区"),
    box("F", 59, 97, "区域差异化管控", "12 个区域分组\n现状、成因、季节、对策"),
    box("F", 101, 139, "支撑标准修订", "底子和排放水平\n低于各限值的城市比例"),
    box("F", 143, 181, "稳健性检验", "换档界、换口径\n换时段"))
  edge <- c(data = RULE, plain = INK2, obs = NPG[["navy"]], raw = NPG[["cyan"]], dw = NPG[["red"]], zone = INK2)
  fill <- c(data = "#F2F2F2", plain = "white", obs = tint(NPG[["navy"]]), raw = tint(NPG[["cyan"]]),
            dw = tint(NPG[["red"]]), zone = "#F2F2F2")
  boxes$edge <- edge[boxes$kind]
  boxes$fill <- fill[boxes$kind]
  bottom <- function(r) row[[r]] - high[[r]] / 2
  top <- function(r) row[[r]] + high[[r]] / 2
  down <- function(x, from, to) data.frame(x = x, xend = x, y = bottom(from), yend = top(to))
  arrows <- rbind(
    down(57, "A", "B"), down(110, "A", "B"),
    data.frame(x = 117, xend = 125, y = row[["B"]], yend = row[["B"]]),
    down(39, "B", "C"), down(93, "B", "C"), down(153, "B", "C"),
    down(39, "C", "D"), down(93, "C", "D"), down(153, "C", "D"),
    down(39, "D", "E"), down(93, "D", "E"), down(153, "D", "E"),
    down(36, "E", "F"), down(78, "E", "F"), down(120, "E", "F"), down(162, "E", "F"))
  stages <- data.frame(y = row, label = c("数据", "预处理", "基线与\n评价值", "分档", "分区", "应用"))
  ggplot() +
    geom_segment(aes(x, y, xend = xend, yend = yend), arrows, colour = INK2, linewidth = 0.3,
                 arrow = arrow(length = unit(1.1, "mm"), type = "closed")) +
    geom_rect(aes(xmin = x0, xmax = x1, ymin = y0, ymax = y1), boxes, fill = boxes$fill, colour = boxes$edge,
              linewidth = ifelse(boxes$kind %in% c("obs", "raw", "dw"), 0.45, 0.3)) +
    geom_text(aes((x0 + x1) / 2, y1 - 1.6, label = title), boxes, vjust = 1, size = 6.5 / PT, family = family,
              fontface = "bold", colour = INK) +
    geom_text(aes((x0 + x1) / 2, y1 - 5, label = body), boxes, vjust = 1, size = 6 / PT, family = family,
              colour = INK, lineheight = 1.1) +
    geom_text(aes(7.5, y, label = label), stages, size = 6.5 / PT, family = family, fontface = "bold",
              colour = INK2, lineheight = 1.05) +
    coord_cartesian(xlim = c(0, W), ylim = c(0, H), expand = FALSE) +
    theme_void(base_family = family) + theme(plot.margin = margin(0, 0, 0, 0))
}

dir.create(cfg$out, showWarnings = FALSE, recursive = TRUE)
save_both(fig_workflow, "fig0_workflow", 183, 109)
save_both(fig_scatter, "fig1_dual_baseline_scatter", 89, 84)
save_both(fig_province, "fig2_province_pm25", 89, 112)
save_both(fig_tiers, "fig3_pm25_tier_map", MAP_WIDTH, MAP_HEIGHT)
save_both(fig_synergy, "fig4_synergy_map", MAP_WIDTH, MAP_HEIGHT)
save_both(fig_tier_synergy, "fig34_tier_synergy_map", MAP_WIDTH, round(89 * MAIN_ASPECT + 18))
save_both(fig_policy, "fig5_policy_map", MAP_WIDTH, MAP_HEIGHT)
save_both(fig_region_profile, "fig6_region_profile", 183, 78)
save_both(fig_region_monthly, "fig7_region_monthly", 183, 78)
cat("出图完成：", cfg$out, "\n")
