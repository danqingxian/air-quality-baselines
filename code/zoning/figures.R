# 出图。由 python -m zoning 调用：Rscript --vanilla zoning/figures.R <参数.json>
#
# 参数 JSON：tables（结果表目录）、stations（站点—城市表）、basemap（china_basemap.gpkg）、
# regions（policy_regions.csv）、out（图的输出目录）、pm25（old/transition/final）、period（如 2023—2025）、
# counts（技术路线图里的数字：air_stations、met_stations、models、cities、years）。
# 每张图写 PNG（600 dpi，Arial，中文自动用微软雅黑）和 PDF（矢量，全部用微软雅黑）。
#
# 版式参照 Nature：单栏 89 mm、双栏 183 mm，正文字号 5—7 pt，细线，图内不写标题。
# 配色：排放档用单一红色的深浅；分类用 NPG 的红、藏青、青、浅橙，"无问题"一律浅灰，无数据为白色。
# 配色的色盲区分度已用 dataviz 的校验脚本检查过。

suppressPackageStartupMessages({
  library(sf); library(ggplot2); library(ggrepel); library(patchwork); library(ragg); library(jsonlite)
})
sf_use_s2(FALSE)

cfg <- fromJSON(commandArgs(trailingOnly = TRUE)[1])
ALBERS <- "+proj=aea +lat_0=0 +lon_0=105 +lat_1=25 +lat_2=47 +x_0=0 +y_0=0 +ellps=GRS80 +units=m +no_defs"
FONT_PNG <- "Arial"
FONT_PDF <- "Microsoft YaHei"
INK <- "#191919"; INK2 <- "#666666"; RULE <- "#BDBDBD"; HAIR <- "#E3E3E3"
CALM <- "#DADADA"; NODATA <- "#FFFFFF"
NPG <- c(red = "#E64B35", navy = "#3C5488", cyan = "#4DBBD5", salmon = "#F39B7F")
TIER <- c("一级" = "#7A1E14", "二级" = "#B5321F", "三级" = "#E64B35", "关注" = "#F2A089", "达标" = CALM)
SYNERGY <- c("协同管控区" = NPG[["red"]], "PM2.5主导区" = NPG[["navy"]], "O3主导区" = NPG[["cyan"]], "巩固区" = CALM)
POLICY <- c("建议纳入重点" = NPG[["red"]], "维持重点" = NPG[["navy"]], "转向臭氧" = NPG[["cyan"]],
            "降为一般管控" = NPG[["salmon"]], "维持现状" = CALM)
NO_RESULT <- "无数据"
PT <- ggplot2::.pt

read_table <- function(name) {
  read.csv(file.path(cfg$tables, name), fileEncoding = "UTF-8-BOM", check.names = FALSE,
           stringsAsFactors = FALSE, na.strings = c("", "NA"))
}

theme_np <- function(family) {
  theme_classic(base_size = 7, base_family = family) + theme(
    axis.line = element_line(linewidth = 0.25, colour = INK),
    axis.ticks = element_line(linewidth = 0.25, colour = INK),
    axis.ticks.length = unit(0.8, "mm"),
    axis.text = element_text(size = 6, colour = INK),
    axis.title = element_text(size = 7, colour = INK),
    legend.title = element_text(size = 6.5, colour = INK, hjust = 0),
    legend.text = element_text(size = 6, colour = INK),
    legend.key.size = unit(2.8, "mm"),
    legend.spacing.y = unit(0.6, "mm"),
    legend.background = element_blank(),
    strip.background = element_blank(),
    strip.text = element_text(size = 6.5, colour = INK),
    plot.margin = margin(1.5, 1.5, 1.5, 1.5, "mm"))
}

with_counts <- function(levels, values) {
  n <- table(factor(values, levels = levels))
  setNames(sprintf("%s（%d）", levels, as.integer(n)), levels)
}

save_both <- function(make, name, width, height) {
  ggsave(file.path(cfg$out, paste0(name, ".png")), make(FONT_PNG), device = agg_png,
         width = width, height = height, units = "mm", dpi = 600, bg = "white")
  ggsave(file.path(cfg$out, paste0(name, ".pdf")), make(FONT_PDF), device = cairo_pdf,
         width = width, height = height, units = "mm", bg = "white")
}

# ---------- 城市与地级面的对应：每个城市取其监测站落点最多的地级面 ----------

basemap <- list(
  prefecture = st_transform(st_read(cfg$basemap, "prefecture", quiet = TRUE), ALBERS),
  province = st_transform(st_read(cfg$basemap, "province", quiet = TRUE), ALBERS),
  boundary = st_transform(st_read(cfg$basemap, "boundary", quiet = TRUE), ALBERS))

# 飞地：监测站不在本单元的面内，直接指定。大兴安岭地区的站都在加格达奇，地理上位于内蒙古鄂伦春自治旗境内。
ENCLAVES <- c("黑龙江|大兴安岭地区" = "232700")

city_polygons <- function(stations, pref, prov) {
  # 只在本省的地级面里找；落在本省面外的站取本省最近的面；飞地按 ENCLAVES 指定。
  pts <- st_transform(st_as_sf(stations, coords = c("经度", "纬度"), crs = 4490), ALBERS)
  pts$省级代码 <- prov$省级代码[match(pts$省份, prov$省份)]
  if (anyNA(pts$省级代码)) stop("站点表里有底图中没有的省份：", paste(unique(pts$省份[is.na(pts$省级代码)]), collapse = "、"))
  code <- character(nrow(pts))
  for (p in unique(pts$省级代码)) {
    rows <- which(pts$省级代码 == p)
    own <- pref[pref$省级代码 == p, ]
    hit <- vapply(st_intersects(pts[rows, ], own), function(i) if (length(i)) i[1] else NA_integer_, 1L)
    miss <- is.na(hit)
    if (any(miss)) hit[miss] <- st_nearest_feature(pts[rows[miss], ], own)
    code[rows] <- own$区划代码[hit]
  }
  unit <- paste(stations$省份, stations$城市, sep = "|")
  best <- tapply(code, unit, function(x) names(which.max(table(x))))
  fixed <- intersect(names(ENCLAVES), names(best))
  best[fixed] <- ENCLAVES[fixed]
  out <- data.frame(省份 = sub("[|].*", "", names(best)), 城市 = sub(".*[|]", "", names(best)),
                    区划代码 = unname(best), stringsAsFactors = FALSE)
  dup <- out$区划代码[duplicated(out$区划代码)]
  if (length(dup)) {
    clash <- out[out$区划代码 %in% dup, ]
    stop("以下城市落在同一个地级面上：", paste(clash$省份, clash$城市, clash$区划代码, collapse = "；"))
  }
  out
}

stations <- read.csv(cfg$stations, fileEncoding = "UTF-8-BOM", stringsAsFactors = FALSE,
                     colClasses = c(监测点编码 = "character"))
lookup <- city_polygons(stations, basemap$prefecture, basemap$province)

# ---------- 地图部件 ----------

lonlat_box <- function(lon, lat, n = 200) {
  # 先在经纬度上加密四条边再投影，投影后的外框才是弯的经纬线
  ring <- rbind(cbind(seq(lon[1], lon[2], length.out = n), lat[1]), cbind(lon[2], seq(lat[1], lat[2], length.out = n)),
                cbind(seq(lon[2], lon[1], length.out = n), lat[2]), cbind(lon[1], seq(lat[2], lat[1], length.out = n)))
  st_transform(st_sfc(st_polygon(list(rbind(ring, ring[1, ]))), crs = 4490), ALBERS)
}

pad <- function(box, x = 0.015, y = 0.02) {
  dx <- box[["xmax"]] - box[["xmin"]]; dy <- box[["ymax"]] - box[["ymin"]]
  c(xmin = box[["xmin"]] - dx * x, xmax = box[["xmax"]] + dx * x, ymin = box[["ymin"]] - dy * y,
    ymax = box[["ymax"]] + dy * y)
}

project <- function(lon, lat) st_coordinates(st_transform(st_sfc(st_point(c(lon, lat)), crs = 4490), ALBERS))[1, ]

# 主图范围：本土和海南、台湾（北纬 17.5° 以北）。南海诸岛按主图约 0.42 倍的比例放进右下角小图，
# 小图放在东经 125.4° 以东（钓鱼岛、赤尾屿以东），主图框向东加宽到放得下小图为止。
LAND <- pad(st_bbox(st_intersection(st_union(basemap$province), lonlat_box(c(70, 140), c(17.5, 56)))))
SEA <- st_bbox(lonlat_box(c(106.5, 122.5), c(3, 23.6)))
INSET_SCALE <- 0.42
inset_w <- (SEA[["xmax"]] - SEA[["xmin"]]) * INSET_SCALE
inset_h <- (SEA[["ymax"]] - SEA[["ymin"]]) * INSET_SCALE
inset_left <- project(125.4, 23)[["X"]]
MAIN <- LAND
MAIN[["xmax"]] <- max(LAND[["xmax"]], inset_left + inset_w + 40000)
MAIN_ASPECT <- (MAIN[["ymax"]] - MAIN[["ymin"]]) / (MAIN[["xmax"]] - MAIN[["xmin"]])
frac_x <- function(x) (x - MAIN[["xmin"]]) / (MAIN[["xmax"]] - MAIN[["xmin"]])
frac_y <- function(y) (y - MAIN[["ymin"]]) / (MAIN[["ymax"]] - MAIN[["ymin"]])
INSET <- c(left = frac_x(MAIN[["xmax"]] - 20000 - inset_w), right = frac_x(MAIN[["xmax"]] - 20000),
           bottom = frac_y(MAIN[["ymin"]] + 20000), top = frac_y(MAIN[["ymin"]] + 20000 + inset_h))

at_fraction <- function(fx, fy) c(MAIN[["xmin"]] + fx * (MAIN[["xmax"]] - MAIN[["xmin"]]),
                                   MAIN[["ymin"]] + fy * (MAIN[["ymax"]] - MAIN[["ymin"]]))

north_arrow <- function(xy, size = 170000) {
  # 箭头指向当地真北（等积圆锥投影里经线是斜的）
  here <- st_transform(st_sfc(st_point(xy), crs = ALBERS), 4490)
  lonlat <- st_coordinates(here)
  tip <- st_coordinates(st_transform(st_sfc(st_point(c(lonlat[1], lonlat[2] + 1)), crs = 4490), ALBERS))
  dir <- (tip - xy) / sqrt(sum((tip - xy)^2))
  normal <- c(-dir[2], dir[1])
  apex <- xy + dir * size
  left <- xy - normal * size * 0.3 - dir * size * 0.15
  right <- xy + normal * size * 0.3 - dir * size * 0.15
  list(
    geom_polygon(aes(x, y), data.frame(x = c(apex[1], left[1], xy[1]), y = c(apex[2], left[2], xy[2])),
                 fill = INK, colour = INK, linewidth = 0.2, inherit.aes = FALSE),
    geom_polygon(aes(x, y), data.frame(x = c(apex[1], xy[1], right[1]), y = c(apex[2], xy[2], right[2])),
                 fill = "white", colour = INK, linewidth = 0.2, inherit.aes = FALSE),
    annotate("text", x = apex[1] + dir[1] * size * 0.32, y = apex[2] + dir[2] * size * 0.32, label = "N",
             size = 6.5 / PT, colour = INK, family = FONT_PNG, fontface = "bold"))
}

scale_bar <- function(xy, family, km = c(0, 250, 500, 1000), height = 32000) {
  x <- xy[1] + km * 1000
  blocks <- data.frame(xmin = head(x, -1), xmax = tail(x, -1), ymin = xy[2], ymax = xy[2] + height)
  blocks$fill <- rep(c(INK, "white"), length.out = nrow(blocks))
  list(
    geom_rect(aes(xmin = xmin, xmax = xmax, ymin = ymin, ymax = ymax), blocks, fill = blocks$fill,
              colour = INK, linewidth = 0.2, inherit.aes = FALSE),
    annotate("text", x = x, y = xy[2] + height + 40000, label = c(km[-length(km)], paste(km[length(km)], "km")),
             size = 5 / PT, colour = INK, family = family, vjust = 0))
}

fill_layer <- function(values, palette, legend_title, family, nrow = NULL) {
  # values：区划代码 → 类别。没有对应城市或无法分类的地级面留白，描浅灰边。
  pref <- basemap$prefecture
  pref$类别 <- values[pref$区划代码]
  pref$类别[is.na(pref$类别) | !pref$类别 %in% names(palette)] <- NO_RESULT
  levels <- c(names(palette), NO_RESULT)
  pref$类别 <- factor(pref$类别, levels = levels)
  blank <- pref$类别 == NO_RESULT
  shown <- values[values %in% names(palette)]
  labels <- c(with_counts(names(palette), shown), setNames(NO_RESULT, NO_RESULT))
  list(
    geom_sf(data = pref[!blank, ], aes(fill = 类别), colour = "white", linewidth = 0.06),
    geom_sf(data = pref[blank, ], aes(fill = 类别), colour = RULE, linewidth = 0.06),
    scale_fill_manual(values = c(palette, setNames(NODATA, NO_RESULT)), breaks = levels, labels = labels,
                      name = legend_title, drop = FALSE,
                      guide = guide_legend(nrow = nrow, override.aes = list(colour = RULE, linewidth = 0.15))))
}

outline_layers <- function() {
  b <- basemap$boundary
  list(
    geom_sf(data = basemap$province, fill = NA, colour = "#7F7F7F", linewidth = 0.16),
    geom_sf(data = b[b$类型 == "国界", ], colour = INK, linewidth = 0.3),
    geom_sf(data = b[b$类型 == "未定国界", ], colour = INK, linewidth = 0.3, linetype = "22"))
}

china_map <- function(layers, family, extra = list(), legend = "inside") {
  # legend = "inside" 时图例放在左下角的空白处；"bottom" 时放在图下方，用于两图并排的窄图
  compact <- legend != "inside"   # 窄图：比例尺少标一个刻度，南海诸岛的字缩小并离边框远一点
  legend_theme <- if (legend == "inside") {
    theme(legend.position = "inside", legend.position.inside = c(0.008, 0.012), legend.justification = c(0, 0))
  } else {
    theme(legend.position = "bottom", legend.justification = c(0, 1), legend.title.position = "top",
          legend.margin = margin(0, 0, 0, 0), legend.box.spacing = unit(1, "mm"))
  }
  main <- ggplot() + layers + outline_layers() + extra +
    north_arrow(at_fraction(0.035, 0.86)) +
    scale_bar(at_fraction(0.31, 0.035), family, km = if (compact) c(0, 500, 1000) else c(0, 250, 500, 1000)) +
    coord_sf(crs = ALBERS, xlim = MAIN[c("xmin", "xmax")], ylim = MAIN[c("ymin", "ymax")], expand = FALSE,
             default_crs = NULL) +
    scale_x_continuous(breaks = seq(80, 130, 10)) + scale_y_continuous(breaks = seq(20, 50, 10)) +
    theme_np(family) + theme(
      panel.border = element_rect(fill = NA, colour = INK, linewidth = 0.3),
      panel.grid.major = element_line(colour = HAIR, linewidth = 0.15),
      axis.line = element_blank(), axis.title = element_blank(),
      axis.text = element_text(size = 5.5, colour = INK2)) +
    legend_theme
  sea <- ggplot() + layers + outline_layers() +
    annotate("text", x = SEA[["xmax"]] - 50000, y = SEA[["ymin"]] + if (compact) 120000 else 50000,
             label = "南海诸岛", size = (if (compact) 4.5 else 5) / PT, colour = INK, family = family,
             hjust = 1, vjust = 0) +
    coord_sf(crs = ALBERS, xlim = SEA[c("xmin", "xmax")], ylim = SEA[c("ymin", "ymax")], expand = FALSE,
             datum = NA) +
    theme_void(base_family = family) +
    theme(legend.position = "none", panel.background = element_rect(fill = "white", colour = NA),
          panel.border = element_rect(fill = NA, colour = INK, linewidth = 0.3))
  main + inset_element(sea, left = INSET[["left"]], bottom = INSET[["bottom"]], right = INSET[["right"]],
                       top = INSET[["top"]], align_to = "panel")
}

MAP_WIDTH <- 183
MAP_HEIGHT <- round(MAP_WIDTH * MAIN_ASPECT + 10)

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

fig_scatter <- function(family) {
  t <- pm[pm$空间尺度 == "城市" & !is.na(pm$去气象基线) & !is.na(pm$原始基线), ]
  levels <- c(names(TIER), "无法分类")
  t$排放档 <- factor(ifelse(t$排放档 %in% names(TIER), t$排放档, "无法分类"), levels = levels)
  hot <- t[t$原始基线 > lim$transition, ]
  near <- hot[hot$去气象基线 < 55, ]     # 挤在主群里的，标签拉到对角线左上方的空白处
  far <- hot[hot$去气象基线 >= 55, ]
  top <- ceiling(max(t$去气象基线) / 10) * 10
  ymax <- ceiling(max(t$原始基线) / 10) * 10
  rules <- data.frame(v = c(lim$final, lim$transition, lim$old), lab = c("最终值", "过渡值", "旧标准"))
  label <- function(data, ...) geom_text_repel(
    data = data, aes(label = 区域名称), size = 5.5 / PT, family = family, colour = INK, bg.color = "white",
    bg.r = 0.12, segment.size = 0.2, segment.colour = INK2, min.segment.length = 0, box.padding = 0.25,
    point.padding = 0.1, max.overlaps = Inf, seed = 7, ...)
  ggplot(t, aes(去气象基线, 原始基线)) +
    geom_abline(slope = 1, intercept = 0, colour = HAIR, linewidth = 0.3) +
    geom_vline(xintercept = rules$v, colour = RULE, linewidth = 0.25) +
    geom_hline(yintercept = c(lim$final, lim$transition), colour = RULE, linewidth = 0.25) +
    annotate("text", x = rules$v, y = ymax, label = paste(rules$lab, rules$v), angle = 90, hjust = 1, vjust = -0.5,
             size = 5 / PT, colour = INK2, family = family) +
    annotate("text", x = top, y = c(lim$final, lim$transition), label = paste(c("最终值", "过渡值"),
             c(lim$final, lim$transition)), hjust = 1, vjust = -0.5, size = 5 / PT, colour = INK2, family = family) +
    annotate("text", x = ymax * 0.93, y = ymax * 0.93, label = "1:1", hjust = 1.3, vjust = 0, size = 5 / PT,
             colour = INK2, family = family) +
    geom_point(aes(fill = 排放档, colour = 排放档), shape = 21, stroke = 0.2, size = 1.35) +
    label(near, nudge_x = -9, nudge_y = 7, direction = "both", force = 2) +
    label(far, nudge_y = -2.5) +
    scale_fill_manual(values = c(TIER, "无法分类" = "white"), labels = with_counts(levels, t$排放档),
                      name = "排放档（城市数）", drop = FALSE) +
    scale_colour_manual(values = c(setNames(rep("white", length(TIER)), names(TIER)), "无法分类" = INK2),
                        labels = with_counts(levels, t$排放档), name = "排放档（城市数）", drop = FALSE) +
    scale_x_continuous(limits = c(0, top), breaks = seq(0, top, 10), expand = c(0, 0)) +
    scale_y_continuous(limits = c(0, ymax), breaks = seq(0, ymax, 10), expand = c(0, 0)) +
    labs(x = "去气象基线（µg/m³）", y = "原始基线（µg/m³）") +
    theme_np(family) +
    theme(legend.position = "inside", legend.position.inside = c(0.02, 0.98), legend.justification = c(0, 1))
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
save_both(fig_scatter, "fig1_dual_baseline_scatter", 89, 78)
save_both(fig_province, "fig2_province_pm25", 89, 112)
save_both(fig_tiers, "fig3_pm25_tier_map", MAP_WIDTH, MAP_HEIGHT)
save_both(fig_synergy, "fig4_synergy_map", MAP_WIDTH, MAP_HEIGHT)
save_both(fig_tier_synergy, "fig34_tier_synergy_map", MAP_WIDTH, round(89 * MAIN_ASPECT + 18))
save_both(fig_policy, "fig5_policy_map", MAP_WIDTH, MAP_HEIGHT)
save_both(fig_region_profile, "fig6_region_profile", 183, 78)
save_both(fig_region_monthly, "fig7_region_monthly", 183, 78)
cat("出图完成：", cfg$out, "\n")
