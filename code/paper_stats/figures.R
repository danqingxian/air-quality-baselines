# 论文结果 ①②③ 的图。由 python -m paper_stats 调用：Rscript --vanilla paper_stats/figures.R <参数.json>
#
# 参数 JSON：stats（paper_stats 结果表目录）、stations（站点—城市表）、basemap、out（图的输出目录）、
# plotkit（公用部件 zoning/plotkit.R 的路径）。
#
#   图 2 去气象效果：全国逐月的观测和去气象浓度、七个地理分区逐月的气象和季节分量
#   图 3 两种基线对比：各省三值和相对差、城市相对差分布图
#   图 4 2020—2025 年变化：全国中位数的逐年变化、城市原始基线 Theil–Sen 斜率的分布
#   图 5 对标国内外标准：各标准下已达标、有下降潜力、有压力的城市占比
#
# 配色沿用 zoning 的图：原始基线青、去气象基线红、观测藏青。正负用蓝红两色，中间为浅灰。
# 三类城市的蓝、橙、红已用 dataviz 的校验脚本检查过（色盲区分度和亮度都通过）。

cfg <- jsonlite::fromJSON(commandArgs(trailingOnly = TRUE)[1])
source(cfg$plotkit, encoding = "UTF-8")   # 配色、版式、底图和地图部件

read_stats <- function(name) {
  read.csv(file.path(cfg$stats, name), fileEncoding = "UTF-8-BOM", check.names = FALSE,
           stringsAsFactors = FALSE, na.strings = c("", "NA"))
}

SERIES <- c("原始基线" = NPG[["cyan"]], "去气象基线" = NPG[["red"]], "观测年均" = NPG[["navy"]])
SHAPES <- c("原始基线" = 21, "去气象基线" = 22, "观测年均" = 23)
UP <- "#B5321F"; DOWN <- "#2F6DB5"; MID <- "#F4F4F4"
DIVISIONS <- c("东北", "华北", "西北", "华中", "华东", "西南", "华南")   # 大致由北向南
STATUS <- c("已达标" = "#5A8FD8", "有下降潜力" = "#EF9A5E", "有压力" = "#B5321F")
REL <- c("< −5%" = "#86A8D8", "−5%—5%" = "#E4E4E4", "5%—20%" = "#F5C6B3", "20%—40%" = "#EC8C6C",
         "40%—60%" = "#C8402A", "≥ 60%" = "#7A1E14")

minus <- function(x) gsub("-", "−", x)
signed <- function(x, digits = 1) {
  r <- round(x, digits)
  minus(ifelse(r == 0, sprintf(paste0("%.", digits, "f"), 0), sprintf(paste0("%+.", digits, "f"), r)))
}
spread <- function(y, gap) {
  # 末端标签的纵坐标：按原顺序排开，相邻两个至少相隔 gap，整体仍以原位置为中心
  o <- order(y); v <- y[o]
  for (i in seq_along(v)[-1]) v[i] <- max(v[i], v[i - 1] + gap)
  v <- v - (mean(v) - mean(y[o]))
  y[o] <- v
  y
}
tags <- function(family) theme(plot.tag = element_text(size = 8, face = "bold", family = family, colour = INK))

# ---------- 图 2：去气象效果 ----------

fig_deweather <- function(family) {
  m <- read_stats("weather_component_monthly.csv")
  sign_fill <- c("观测高于去气象" = UP, "观测低于去气象" = DOWN)
  line_panel <- function(pol, ylab, legend) {
    d <- m[m$范围 == "全国" & m$污染物 == pol, ]
    d <- d[order(d$月), ]
    x <- seq(1, 12, by = 0.02)
    band <- data.frame(x = x, obs = approx(d$月, d$观测_中位数, x)$y, dw = approx(d$月, d$去气象_中位数, x)$y)
    ext <- d[c(which.max(d$气象分量_中位数), which.min(d$气象分量_中位数)), ]
    ext$文字 <- signed(ext$气象分量_中位数)
    ext$vjust <- ifelse(ext$气象分量_中位数 > 0, -0.9, 1.9)
    ext$hjust <- ifelse(ext$月 == 1, -0.15, ifelse(ext$月 == 12, 1.15, 0.5))   # 两端的标注往里收
    ends <- data.frame(x = 12.3, y = c(d$观测_中位数[12], d$去气象_中位数[12]), 文字 = c("观测", "去气象"))
    ggplot() +
      geom_ribbon(aes(x, ymin = dw, ymax = pmax(obs, dw), fill = "观测高于去气象"), band, alpha = 0.3) +
      geom_ribbon(aes(x, ymin = pmin(obs, dw), ymax = dw, fill = "观测低于去气象"), band, alpha = 0.3) +
      geom_line(aes(月, 去气象_中位数), d, colour = INK2, linewidth = 0.4, linetype = "22") +
      geom_line(aes(月, 观测_中位数), d, colour = INK, linewidth = 0.45) +
      geom_point(aes(月, 观测_中位数), d, colour = INK, size = 0.8) +
      geom_text(aes(月, 观测_中位数, label = 文字, vjust = vjust, hjust = hjust), ext, size = 5.5 / PT,
                family = family, colour = INK) +
      geom_text(aes(x, y, label = 文字), ends, hjust = 0, size = 5.5 / PT, family = family, colour = INK2) +
      scale_fill_manual(values = sign_fill, name = "气象和季节分量", breaks = names(sign_fill),
                        labels = c("为正（观测高于去气象）", "为负（观测低于去气象）")) +
      scale_x_continuous(breaks = 1:12, expand = expansion(add = c(0.3, 1.9))) +
      scale_y_continuous(expand = expansion(mult = c(0.12, 0.12))) +
      labs(x = "月份", y = ylab) +
      theme_np(family) +
      theme(legend.position = if (legend) "top" else "none", legend.justification = c(0, 1),
            legend.title.position = "left", legend.margin = margin(0, 0, 0, 0),
            legend.box.spacing = unit(0.8, "mm"), legend.key.size = unit(2.4, "mm"))
  }
  heat <- function(pol, title, show_labels) {
    d <- m[m$范围 %in% DIVISIONS & m$污染物 == pol, ]
    d$范围 <- factor(d$范围, levels = rev(DIVISIONS))
    top <- ceiling(max(abs(d$气象分量_中位数)) / 10) * 10
    ggplot(d, aes(factor(月, levels = 1:12), 范围, fill = 气象分量_中位数)) +
      geom_tile(colour = "white", linewidth = 0.35) +
      scale_fill_gradient2(low = DOWN, mid = MID, high = UP, midpoint = 0, limits = c(-top, top),
                           breaks = pretty(c(-top, top), n = 4), labels = function(v) minus(v), name = title,
                           guide = guide_colourbar(barwidth = unit(30, "mm"), barheight = unit(1.6, "mm"),
                                                   title.position = "left", title.vjust = 1)) +
      scale_x_discrete(expand = c(0, 0)) + scale_y_discrete(expand = c(0, 0)) +
      labs(x = "月份", y = NULL) +
      theme_np(family) +
      theme(axis.line = element_blank(), axis.ticks = element_blank(),
            axis.text.y = if (show_labels) element_text(size = 6, colour = INK) else element_blank(),
            legend.position = "bottom", legend.justification = c(0, 1), legend.margin = margin(0, 0, 0, 0),
            legend.box.spacing = unit(1, "mm"))
  }
  a <- line_panel("PM25", "PM2.5（µg/m³）", TRUE)
  b <- line_panel("O3", "O3 日最大 8 h（µg/m³）", FALSE)
  c <- heat("PM25", "PM2.5 气象和季节分量（µg/m³）", TRUE)
  d <- heat("O3", "O3 气象和季节分量（µg/m³）", FALSE)
  (a | b) / (c | d) + plot_layout(heights = c(1.3, 1)) + plot_annotation(tag_levels = "a") & tags(family)
}

# ---------- 图 3：两种基线对比 ----------

rel_class <- function(x) {
  as.character(cut(x, c(-Inf, -5, 5, 20, 40, 60, Inf), labels = names(REL), right = FALSE))
}

rel_legend <- function(family) {
  # 两张分布图共用的图例：一条色带，类别写在色块下方，无数据单列在右边
  k <- data.frame(i = seq_along(REL), lab = names(REL), fill = unname(REL))
  none <- data.frame(i = length(REL) + 1.5, lab = NO_RESULT)
  ggplot() +
    geom_tile(aes(i, 0), k, fill = k$fill, width = 1, height = 0.6) +
    geom_tile(aes(i, 0), none, fill = NODATA, colour = RULE, linewidth = 0.2, width = 0.7, height = 0.6) +
    geom_text(aes(i, -0.5, label = lab), rbind(k[c("i", "lab")], none), vjust = 1, size = 5.5 / PT,
              family = family, colour = INK) +
    annotate("text", x = 0.3, y = 0, label = "城市的相对差", hjust = 1, size = 6 / PT, family = family,
             colour = INK) +
    coord_cartesian(xlim = c(0.5, length(REL) + 1.85), ylim = c(-1.9, 0.35), expand = FALSE, clip = "off") +
    theme_void(base_family = family) + theme(plot.margin = margin(0, 0, 0, 0))
}

fig_baselines <- function(family) {
  p <- read_stats("baseline_province.csv")
  n <- read_stats("baseline_national.csv")
  pm <- p[p$污染物 == "PM25", ]
  levels <- c(pm$省份[order(pm$相对差_pct)], "全国")   # 自下而上：相对差由小到大，最上方为全国
  dumbbell <- function(pol, xlim, breaks, xlab, show_labels) {
    t <- p[p$污染物 == pol, c("省份", "原始基线", "去气象基线", "观测年均", "相对差_pct")]
    nat <- n[n$污染物 == pol, ]
    t <- rbind(t, data.frame(省份 = "全国", 原始基线 = nat$原始基线_中位数, 去气象基线 = nat$去气象基线_中位数,
                             观测年均 = nat$观测年均_中位数, 相对差_pct = nat$相对差_pct_中位数))
    t$组 <- factor(ifelse(t$省份 == "全国", "全国", "各省"), levels = c("全国", "各省"))
    t$省份 <- factor(t$省份, levels = levels)
    long <- do.call(rbind, lapply(names(SERIES), function(s)
      data.frame(省份 = t$省份, 组 = t$组, 量 = s, 值 = t[[s]])))
    long$量 <- factor(long$量, levels = names(SERIES))
    long <- long[order(match(long$量, c("观测年均", "原始基线", "去气象基线"))), ]
    head <- t[t$省份 == "全国", ]
    ggplot() +
      geom_segment(aes(x = 原始基线, xend = 去气象基线, y = 省份, yend = 省份), t, colour = HAIR, linewidth = 0.9) +
      geom_point(aes(值, 省份, fill = 量, shape = 量), long, colour = "white", stroke = 0.15, size = 1.45) +
      geom_text(aes(xlim[2], 省份, label = paste0(signed(相对差_pct, 0), "%")), t, hjust = 1,
                size = 5.3 / PT, family = family, colour = INK2) +
      geom_text(aes(xlim[2], 省份, label = "相对差"), head, hjust = 1, vjust = -1.5, size = 5.3 / PT,
                family = family, colour = INK2) +
      facet_grid(组 ~ ., scales = "free_y", space = "free_y") +
      scale_fill_manual(values = SERIES, name = NULL) + scale_shape_manual(values = SHAPES, name = NULL) +
      scale_x_continuous(breaks = breaks, expand = expansion(0), guide = guide_axis(cap = "both")) +
      scale_y_discrete(expand = expansion(add = 0.7)) +
      coord_cartesian(xlim = xlim, clip = "off") +
      labs(x = xlab, y = NULL) +
      theme_np(family) +
      theme(axis.line.y = element_blank(), axis.ticks.y = element_blank(),
            axis.text.y = if (show_labels) element_text(size = 5.8, colour = INK) else element_blank(),
            strip.text = element_blank(), panel.spacing.y = unit(2.2, "mm"),
            panel.grid.major.y = element_line(colour = "#F2F2F2", linewidth = 0.2))
  }
  a <- dumbbell("PM25", c(0, 56), seq(0, 50, 10), "PM2.5（µg/m³）", TRUE)
  b <- dumbbell("O3", c(60, 124), seq(60, 110, 10), "O3 日最大 8 h（µg/m³）", FALSE)

  city <- read_stats("baseline_city.csv")
  city <- merge(city[!is.na(city$相对差_pct), ], lookup, by = c("省份", "城市"))
  map_panel <- function(pol, title) {
    d <- city[city$污染物 == pol, ]
    m <- china_map(fill_layer(setNames(rel_class(d$相对差_pct), d$区划代码), REL, NULL, family), family,
                   extra = list(labs(title = title)), legend = "bottom") &
      theme(legend.position = "none", plot.title = element_text(size = 7, colour = INK, hjust = 0.5,
                                                               margin = margin(0, 0, 1, 0, "mm")))
    wrap_elements(full = m)
  }
  c <- map_panel("PM25", "PM2.5")
  d <- map_panel("O3", "O3")
  key <- plot_spacer() + rel_legend(family) + plot_spacer() + plot_layout(widths = c(1, 2.2, 1)) &
    theme(plot.margin = margin(0, 0, 0, 0))
  top <- (a | b) + plot_layout(guides = "collect") & theme(legend.position = "top", legend.justification = c(0, 1),
                                                           legend.margin = margin(0, 0, 0, 0),
                                                           legend.box.spacing = unit(0.8, "mm"))
  top / (c | d) / wrap_elements(full = key, ignore_tag = TRUE) +
    plot_layout(heights = c(FIG3_TOP, FIG3_MAP, FIG3_KEY)) + plot_annotation(tag_levels = "a") & tags(family)
}

# ---------- 图 4：2020—2025 年变化 ----------

fig_trend <- function(family) {
  y <- read_stats("baseline_yearly.csv")
  tr <- read_stats("baseline_trends.csv")
  line_panel <- function(pol, ylab) {
    d <- y[y$污染物 == pol, ]
    long <- do.call(rbind, lapply(names(SERIES), function(s)
      data.frame(年份 = d$年份, 量 = s, 值 = d[[paste0(s, "_中位数")]], lo = d[[paste0(s, "_P25")]],
                 hi = d[[paste0(s, "_P75")]])))
    long$量 <- factor(long$量, levels = names(SERIES))
    long$x <- long$年份 + c("原始基线" = -0.14, "去气象基线" = 0, "观测年均" = 0.14)[as.character(long$量)]
    ends <- long[long$年份 == max(long$年份), ]
    ends$y <- spread(ends$值, 0.075 * diff(range(long$lo, long$hi)))
    ggplot(long, aes(x, 值, colour = 量)) +
      geom_linerange(aes(ymin = lo, ymax = hi), linewidth = 0.3, alpha = 0.55) +
      geom_line(linewidth = 0.45) +
      geom_point(aes(fill = 量, shape = 量), colour = "white", stroke = 0.15, size = 1.5) +
      geom_text(aes(max(long$x) + 0.2, y, label = 量), ends, hjust = 0, size = 5.5 / PT, family = family) +
      scale_colour_manual(values = SERIES, guide = "none") + scale_fill_manual(values = SERIES, guide = "none") +
      scale_shape_manual(values = SHAPES, guide = "none") +
      scale_x_continuous(breaks = 2020:2025, expand = expansion(add = c(0.3, 1.3))) +
      labs(x = NULL, y = ylab) +
      theme_np(family)
  }
  hist_panel <- function(pol, xlab) {
    s <- tr[tr$污染物 == pol & !is.na(tr$原始基线斜率), ]
    s$方向 <- factor(ifelse(s$原始基线斜率 < 0, "下降", "上升"), levels = c("下降", "上升"))
    share <- 100 * mean(s$原始基线斜率 < 0)
    lim <- quantile(s$原始基线斜率, c(0.01, 0.99))
    lim <- c(floor(lim[[1]] * 2) / 2, ceiling(lim[[2]] * 2) / 2)
    note <- data.frame(x = c(lim[1], lim[2]), hjust = c(0, 1),
                       文字 = c(sprintf("下降 %.0f%%", share), sprintf("上升 %.0f%%", 100 - share)),
                       方向 = c("下降", "上升"))
    ggplot(s, aes(原始基线斜率, fill = 方向)) +
      geom_histogram(binwidth = 0.25, boundary = 0, colour = "white", linewidth = 0.15) +
      geom_vline(xintercept = 0, colour = INK, linewidth = 0.25) +
      geom_text(aes(x, Inf, label = 文字, hjust = hjust), note, vjust = 1.4, size = 6 / PT, family = family,
                colour = INK, inherit.aes = FALSE) +
      scale_fill_manual(values = c("下降" = DOWN, "上升" = UP), guide = "none") +
      scale_x_continuous(breaks = seq(ceiling(lim[1]), floor(lim[2]), by = if (diff(lim) > 8) 2 else 1),
                         labels = function(v) minus(v)) +
      scale_y_continuous(expand = expansion(mult = c(0, 0.15))) +
      coord_cartesian(xlim = lim) +
      labs(x = xlab, y = "城市数") +
      theme_np(family)
  }
  a <- line_panel("PM25", "PM2.5（µg/m³）")
  b <- line_panel("O3", "O3 日最大 8 h（µg/m³）")
  c <- hist_panel("PM25", "PM2.5 原始基线斜率（µg/m³/a）")
  d <- hist_panel("O3", "O3 原始基线斜率（µg/m³/a）")
  (a | b) / (c | d) + plot_layout(heights = c(1.15, 1)) + plot_annotation(tag_levels = "a") & tags(family)
}

# ---------- 图 5：对标国内外标准 ----------
# 按原始基线分三类；黑色短竖线标出按去气象基线判断时"有压力"的起点。数值相同、指标相同的标准合成一行。

SHORT <- c("GB 3095—2012|二级" = "旧国标", "GB 3095—2026|过渡值" = "新国标过渡值",
           "GB 3095—2026|最终值" = "新国标最终值", "GB 3095—2026|二级" = "国标",
           "WHO AQG 2021|IT-1" = "WHO IT-1", "WHO AQG 2021|IT-2" = "WHO IT-2", "WHO AQG 2021|IT-3" = "WHO IT-3",
           "WHO AQG 2021|IT-4" = "WHO IT-4", "WHO AQG 2021|AQG" = "WHO 指导值", "US NAAQS|一级" = "美国",
           "EU 2024/2881|2030 限值" = "欧盟 2030", "EU 2024/2881|目标值" = "欧盟")
METRIC <- c("年均值" = "年均值", "MDA8 第 90 百分位数" = "第 90 百分位数", "MDA8 第 99 百分位数" = "第 99 百分位数",
            "峰值季 MDA8 均值" = "峰值季均值", "MDA8 年第 4 高值" = "年第 4 高值", "MDA8 年第 19 高值" = "年第 19 高值")

fig_standards <- function(family) {
  s <- read_stats("standards_compare.csv")
  raw <- s[s$基线 == "原始基线", ]
  dw <- s[s$基线 == "去气象基线", ]
  raw$压力_去气象 <- dw$有压力_pct[match(paste(raw$污染物, raw$标准, raw$级别, raw$指标),
                                     paste(dw$污染物, dw$标准, dw$级别, dw$指标))]
  raw$名称 <- SHORT[paste(raw$标准, raw$级别, sep = "|")]
  if (anyNA(raw$名称)) stop("standards.csv 里有图 5 没有简称的标准")
  panel <- function(pol, title, show_metric, bar) {
    t <- raw[raw$污染物 == pol, ]
    key <- paste(t$指标, t$限值)
    rows <- do.call(rbind, lapply(split(t, factor(key, levels = unique(key))), function(g)
      cbind(g[1, ], 合称 = paste(g$名称, collapse = " / "))))
    rows$行 <- paste0(rows$限值, "  ", rows$合称)
    rows$指标名 <- factor(METRIC[rows$指标], levels = unique(METRIC[rows$指标]))
    rows <- rows[order(rows$指标名, -rows$限值), ]
    rows$行 <- factor(rows$行, levels = rev(rows$行))
    long <- do.call(rbind, lapply(names(STATUS), function(k)
      data.frame(行 = rows$行, 指标名 = rows$指标名, 类 = k, 占比 = rows[[paste0(k, "_pct")]])))
    long$类 <- factor(long$类, levels = names(STATUS))
    long <- long[order(long$行, long$类), ]
    long$右 <- ave(long$占比, long$行, FUN = cumsum)
    long$中 <- long$右 - long$占比 / 2
    long$文字 <- ifelse(long$占比 >= 7, sprintf("%.0f", long$占比), "")
    tick <- data.frame(行 = rows$行, 指标名 = rows$指标名, x = 100 - rows$压力_去气象, 量 = "去气象基线口径的压力起点")
    tick <- tick[tick$x < 99.5, ]   # 去气象基线口径下没有压力城市的行不画
    ggplot() +
      geom_col(aes(占比, 行, fill = 类), long, position = position_stack(reverse = TRUE), width = bar,
               colour = "white", linewidth = 0.2) +
      geom_text(aes(中, 行, label = 文字, colour = 类 == "有下降潜力"), long, size = 5.2 / PT, family = family) +
      geom_point(aes(x, 行, shape = 量), tick, size = 2.6, colour = INK) +
      facet_grid(指标名 ~ ., scales = "free_y", space = "free_y", switch = "y") +
      scale_fill_manual(values = STATUS, name = NULL, guide = guide_legend(order = 1)) +
      scale_colour_manual(values = c("TRUE" = INK, "FALSE" = "white"), guide = "none") +
      scale_shape_manual(values = c("去气象基线口径的压力起点" = 124), name = NULL, guide = guide_legend(order = 2)) +
      scale_x_continuous(breaks = c(0, 25, 50, 75, 100), labels = function(v) paste0(v, "%"), expand = c(0, 0)) +
      labs(x = "城市占比", y = NULL, title = title) +
      theme_np(family) +
      theme(axis.line.y = element_blank(), axis.ticks.y = element_blank(),
            plot.title = element_text(size = 7, colour = INK, hjust = 0.5, margin = margin(0, 0, 1.2, 0, "mm")),
            axis.text.y = element_text(size = 5.8, colour = INK), strip.placement = "outside",
            strip.text.y.left = if (show_metric) element_text(angle = 0, size = 6, hjust = 1, colour = INK2)
                                else element_blank(),
            panel.spacing.y = unit(1.4, "mm"))
  }
  # 两栏行数不同，条宽按行距折算，使两栏的条一样粗
  a <- panel("PM25", "PM2.5 年均值", FALSE, 0.5)
  b <- panel("O3", "O3 日最大 8 h", TRUE, 0.78)
  (a | b) + plot_layout(widths = c(1, 1), guides = "collect") + plot_annotation(tag_levels = "a") &
    tags(family) & theme(legend.position = "bottom", legend.justification = "center", legend.margin = margin(0, 0, 0, 0),
                         legend.box.spacing = unit(0.8, "mm"), legend.key.size = unit(2.6, "mm"))
}

FIG3_TOP <- 82; FIG3_MAP <- round(89 * MAIN_ASPECT + 2); FIG3_KEY <- 5
FIG3_HEIGHT <- FIG3_TOP + FIG3_MAP + FIG3_KEY

dir.create(cfg$out, showWarnings = FALSE, recursive = TRUE)
save_both(fig_deweather, "fig2_deweather", 183, 100)
save_both(fig_baselines, "fig3_baseline_compare", 183, FIG3_HEIGHT)
save_both(fig_trend, "fig4_baseline_trend", 183, 92)
save_both(fig_standards, "fig5_standards", 183, 72)
cat("出图完成：", cfg$out, "\n")
