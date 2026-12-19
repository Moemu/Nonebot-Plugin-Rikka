/**
 * Tailwind 配置（离线编译产物 score.css 随包分发，运行时无需 Node）。
 */
module.exports = {
  content: ["../templates/**/*.j2"],
  theme: {
    extend: {
      colors: {
        // Acid 浅色扁平基调：冷银灰底纸 + 纯白卡片 + 礼帽炭黑 + 帽花紫玫瑰
        paper: "#E8E8F0",
        card: "#FFFFFF",
        line: { DEFAULT: "#D2D1E0", soft: "#E4E3EE" },
        ink: { DEFAULT: "#17161E", 2: "#4A4858", 3: "#7B798B" },
        rose: { DEFAULT: "#685DC8", dark: "#4C42A6", soft: "#E9E6FA" },
        // 卡片浅底难度色：绿 / 黄 / 红 / 紫 / 白 / 黑谱清晰区分，同时保持深色文字高对比清晰度
        diff: {
          basic: "#36A429",
          "basic-bg": "#E9F8EC",
          "basic-line": "#AEDFB6",
          "basic-ink": "#207217",

          advanced: "#E59800",
          "advanced-bg": "#FFF6DF",
          "advanced-line": "#ECC878",
          "advanced-ink": "#9A6200",

          expert: "#E63B52",
          "expert-bg": "#FFEBEF",
          "expert-line": "#F2AAB6",
          "expert-ink": "#BE1E35",

          master: "#8438D8",
          "master-bg": "#F1E6FC",
          "master-line": "#CFA8F5",
          "master-ink": "#6922B8",

          // 白谱 Re:MASTER：纯白卡身 + 兰紫边框
          remaster: "#B87FF8",
          "remaster-bg": "#FFFFFF",
          "remaster-line": "#BE95F0",
          "remaster-ink": "#7A2EC7",

          // 黑谱 ULTIMA：冷炭银卡身 + 炭黑脊线
          ultima: "#17161E",
          "ultima-bg": "#DFDEE9",
          "ultima-line": "#A8A6BC",
          "ultima-ink": "#17161E",

          worldsend: "#2680D4",
          "worldsend-bg": "#E8F4FD",
          "worldsend-line": "#A8CEF0",
          "worldsend-ink": "#185FA3",

          // 宴会场 UTAGE：洋红脊线 + 淡樱紫粉卡身，与白谱 Re:MASTER 和红谱 EXPERT 区分
          utage: "#D63384",
          "utage-bg": "#FCE8F3",
          "utage-line": "#EDA6CD",
          "utage-ink": "#A61C60",
        },
      },
      fontFamily: {
        main: [
          "RikkaMain",
          '"PingFang SC"',
          '"Hiragino Sans GB"',
          '"Microsoft YaHei"',
          '"Noto Sans CJK SC"',
          '"Source Han Sans SC"',
          "sans-serif",
        ],
        num: [
          "RikkaNum",
          "RikkaMain",
          '"PingFang SC"',
          '"Microsoft YaHei"',
          '"Noto Sans CJK SC"',
          "sans-serif",
        ],
      },
    },
  },
  plugins: [],
};
