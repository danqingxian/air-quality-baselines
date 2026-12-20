# 由 1:100 万公众版基础地理信息数据生成画图用的底图。只需运行一次。
#
# 在 code/ 目录下运行：Rscript zoning/basemap.R [数据目录，默认 ../data]
# 读取 <数据目录>/basemap/ngcc_1m_2021/ 下 77 个图幅（*.gdb.zip，不必解压），
# 写出 <数据目录>/basemap/china_basemap.gpkg，含三个图层：
#   prefecture  地级单元面：区划代码（6 位）、省级代码
#   province    省级面：省级代码、省份
#   boundary    境界线：要素代码、类型（国界、未定国界、省界、未定省界、特别行政区界、地级界）
# 地级单元按县级区划代码合并：直辖市、台湾、香港、澳门整体算一个单元；
# 省直辖县级行政单位（代码第 3、4 位为 90，如济源、石河子）各自算一个单元。
# 坐标为 CGCS2000 经纬度（EPSG:4490）。图幅接边处的细缝在合并时用 50 米外扩再内缩合上；
# 为减小文件，再在等积投影下按 300 米容差化简。
# 南海诸岛的岛屿和断续国界线都保留，画图时放在右下角小图里。

suppressPackageStartupMessages(library(sf))
sf_use_s2(FALSE)

args <- commandArgs(trailingOnly = TRUE)
root <- if (length(args)) args[1] else file.path("..", "data")
src_dir <- file.path(root, "basemap", "ngcc_1m_2021")
out <- file.path(root, "basemap", "china_basemap.gpkg")
zips <- sort(list.files(src_dir, "[.]gdb[.]zip$", full.names = TRUE))
if (length(zips) != 77) stop(sprintf("%s 下应有 77 个图幅，实际 %d 个", src_dir, length(zips)))

ALBERS <- "+proj=aea +lat_0=0 +lon_0=105 +lat_1=25 +lat_2=47 +x_0=0 +y_0=0 +ellps=GRS80 +units=m +no_defs"
TOLERANCE <- 300
LINES <- c("620201" = "国界", "620202" = "未定国界", "630201" = "省界", "630202" = "未定省界",
           "630400" = "特别行政区界", "640200" = "地级界")
PROVINCES <- c(
  "11" = "北京", "12" = "天津", "13" = "河北", "14" = "山西", "15" = "内蒙古", "21" = "辽宁", "22" = "吉林",
  "23" = "黑龙江", "31" = "上海", "32" = "江苏", "33" = "浙江", "34" = "安徽", "35" = "福建", "36" = "江西",
  "37" = "山东", "41" = "河南", "42" = "湖北", "43" = "湖南", "44" = "广东", "45" = "广西", "46" = "海南",
  "50" = "重庆", "51" = "四川", "52" = "贵州", "53" = "云南", "54" = "西藏", "61" = "陕西", "62" = "甘肃",
  "63" = "青海", "64" = "宁夏", "65" = "新疆", "71" = "台湾", "81" = "香港", "82" = "澳门")
WHOLE <- c("11", "12", "31", "50", "71", "81", "82")   # 整体算一个地级单元

read_sheet <- function(zip) {
  sheet <- sub("[.]zip$", "", basename(zip))
  dsn <- paste0("/vsizip/", normalizePath(zip, "/"), "/", sheet)
  area <- st_read(dsn, "BOUA", quiet = TRUE)
  # 3 位代码是邻国，250100 是海域面，都不要
  area <- area[grepl("^[0-9]{6}$", area$PAC) & area$PAC != "250100", "PAC"]
  line <- st_read(dsn, "BOUL", quiet = TRUE)
  line <- line[line$GB %in% names(LINES), "GB"]
  list(area = area, line = line)
}

unit_key <- function(pac) {
  prov <- substr(pac, 1, 2)
  ifelse(prov %in% WHOLE, paste0(prov, "0000"),
         ifelse(substr(pac, 3, 4) == "90", pac, paste0(substr(pac, 1, 4), "00")))
}

CLOSE <- 50   # 米。图幅接边处有细缝，合并时先外扩再内缩把缝合上

dissolve <- function(x, by) {
  parts <- split(st_geometry(x), by)
  geoms <- lapply(parts, function(g) st_buffer(st_buffer(st_union(st_make_valid(g)), CLOSE), -CLOSE))
  st_sf(key = names(parts), geometry = st_sfc(do.call(c, geoms), crs = st_crs(x)))
}

cat("读取", length(zips), "个图幅\n")
sheets <- lapply(zips, read_sheet)
area <- do.call(rbind, lapply(sheets, `[[`, "area"))
line <- do.call(rbind, lapply(sheets, `[[`, "line"))
area <- st_transform(st_make_valid(area), ALBERS)
line <- st_transform(line, ALBERS)
if (anyNA(LINES[as.character(line$GB)])) stop("境界线里有未定义的要素代码")

unknown <- setdiff(unique(substr(area$PAC, 1, 2)), names(PROVINCES))
if (length(unknown)) stop("出现未知的省级代码：", paste(unknown, collapse = "、"))

cat("合并地级单元和省级面\n")
pref <- dissolve(area, unit_key(area$PAC))
names(pref)[1] <- "区划代码"
pref$省级代码 <- substr(pref$区划代码, 1, 2)
prov <- dissolve(area, substr(area$PAC, 1, 2))
names(prov)[1] <- "省级代码"
prov$省份 <- unname(PROVINCES[prov$省级代码])

simplify <- function(x) st_make_valid(st_simplify(x, preserveTopology = TRUE, dTolerance = TOLERANCE))
pref <- simplify(pref)
prov <- simplify(prov)
line <- st_simplify(line, preserveTopology = TRUE, dTolerance = TOLERANCE)
line$GB <- as.character(line$GB)        # 读进来是数字，按名字取类型前先转成字符
line$类型 <- unname(LINES[line$GB])
names(line)[names(line) == "GB"] <- "要素代码"

geo <- st_crs(4490)
if (file.exists(out)) invisible(file.remove(out))
st_write(st_transform(pref, geo), out, "prefecture", quiet = TRUE)
st_write(st_transform(prov, geo), out, "province", quiet = TRUE, append = TRUE)
st_write(st_transform(line, geo), out, "boundary", quiet = TRUE, append = TRUE)
cat(sprintf("写出 %s：地级单元 %d 个，省级 %d 个，境界线 %d 条\n", out, nrow(pref), nrow(prov), nrow(line)))
