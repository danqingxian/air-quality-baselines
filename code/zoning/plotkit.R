# 出图公用部件：配色、版式、保存、底图和城市—地级面对应、全国地图。
# 由 zoning/figures.R 和 paper_stats/figures.R 在读入参数 cfg 之后 source。用到 cfg 的三项：
# basemap（china_basemap.gpkg）、stations（站点—城市表）、out（图的输出目录）。
# 每张图写 PNG（600 dpi，Arial，中文自动用微软雅黑）和 PDF（矢量，全部用微软雅黑）。
# 版式参照 Nature：单栏 89 mm、双栏 183 mm，正文字号 5—7 pt，细线，图内不写标题。

suppressPackageStartupMessages({
  library(sf); library(ggplot2); library(ggrepel); library(patchwork); library(ragg); library(jsonlite)
})
sf_use_s2(FALSE)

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
