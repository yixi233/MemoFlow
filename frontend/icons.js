// 内置 20 个线性场景图标。所有路径均为本地常量，用户文本不参与 SVG 拼接。
const Icons = (() => {
  const groups = [
    ['灵感记录', 'bulb', 'pen', 'book', 'photo', 'star'],
    ['正事推进', 'case', 'code', 'calendar', 'alert', 'receipt'],
    ['生活琐事', 'cart', 'parcel', 'home', 'tools', 'meal'],
    ['社交休闲', 'chat', 'coffee', 'gift', 'game', 'trip']
  ];
  const shapes = {
    bulb:['灵感','M9 17c0-4-4-4-4-9a7 7 0 0 1 14 0c0 5-4 5-4 9ZM10 21h4M12 17v-6m-2-2 2 2 2-2'],
    pen:['写作','m4 16 12-12a3 3 0 0 1 4 4L8 20l-5 1Zm10-10 4 4M4 16l4 4'],
    book:['阅读','M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14'],
    photo:['摄影','M3 7h4l2-3h6l2 3h4v13H3ZM16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0'],
    star:['收藏','m12 2 3 6.5 7 1-5 5 1 7-6-3.5-6 3.5 1-7-5-5 7-1Z'],
    case:['工作','M3 7h18v13H3ZM8 7V4h8v3M3 11q9 5 18 0M12 13v3'],
    code:['代码','m7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16'],
    calendar:['日程','M3 5h18v16H3ZM7 3v4m10-4v4M3 10h18m-13 5h2m4 0h2'],
    alert:['紧急','M10 4q2-3 4 0l8 15q1 2-2 2H4q-3 0-2-2ZM12 9v5m0 3v.4'],
    receipt:['缴费','M5 3h14v18l-3-2-4 2-4-2-3 2ZM9 7l3 4 3-4m-6 4h6m-6 3h6m-3-3v5'],
    cart:['采购','M2 4h3l2 12h12l3-9H6m4 13a1 1 0 1 1-2 0 1 1 0 1 1 2 0m9 0a1 1 0 1 1-2 0 1 1 0 1 1 2 0'],
    parcel:['快递','m12 2 9 5v10l-9 5-9-5V7ZM3 7l9 5 9-5m-9 5v10M7.5 4.5l9 5V13'],
    home:['居家','m2 11 10-9 10 9m-17-2v12h5v-7h4v7h5V9'],
    tools:['维修','M14 3a6 6 0 0 0-5 8L3 17a3 3 0 0 0 4 4l6-6a6 6 0 0 0 8-7l-4 4-5-5 4-4Z'],
    meal:['吃饭','M4 3v6q0 3 3 3t3-3V3M7 3v18M19 3q-5 3-5 11h5m0-11v18'],
    chat:['联系','M21 11a9 8 0 0 1-12 8l-6 2 1-6a9 8 0 1 1 17-4ZM8 11h.1m4 0h.1m4 0h.1'],
    coffee:['咖啡','M3 8h14v6a6 6 0 0 1-6 6H9a6 6 0 0 1-6-6Zm14 1h2a3 3 0 0 1 0 6h-2M7 3v2m5-2v2'],
    gift:['礼物','M2 8h20v4H2ZM4 12v9h16v-9M12 8v13M12 8C-3 7 9-4 12 8c3-12 15-1 0 0Z'],
    game:['游戏','M8 6h8q4 0 5 6l1 6q-1 4-7-1H9q-6 5-7 1l1-6q1-6 5-6ZM6 12h4M8 10v4m7-1h.3m2-2h.3'],
    trip:['出行','m3 12 18-9-7 18-3-7Zm8 2L21 3'],
    clock:['暂存','M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 6v6l4 2'],
    tag:['自定义','M3 4h10l9 9-9 9-10-10ZM8 8h.1'],
    folder:['文件夹','M2 5h8l2 3h10v12H2ZM2 11h20'],
    export:['导出','M12 3v12m-5-5 5 5 5-5M3 15v6h18v-6'],
    grid:['选择图标','M3 3h7v7H3ZM14 3h7v7h-7ZM3 14h7v7H3Zm14 0v7m-3-3.5h7']
  };
  const draw = key => {
    const [label,d] = Object.hasOwn(shapes,key) ? shapes[key] : shapes.tag;
    return '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' + d + '"/></svg>';
  };
  const rules = [
    ['alert',/紧急|加急|务必|截止|urgent/i],['parcel',/取件|快递|包裹/],
    ['code',/代码|编程|调试|debug|github/i],['receipt',/交费|缴费|账单|报销|还款|付费|话费|水电|房租/],
    ['gift',/礼物|生日/],['trip',/车票|机票|旅行|酒店|出差/],['cart',/采购|买|购物|牛奶|超市/],
    ['chat',/邮件|发信|e-?mail|导师|回电|打电话|联系|回复/i],
    ['book',/看书|阅读|读论文/],['pen',/论文|文档|报告|周报|纪要|PPT|方案|写作/i],
    ['calendar',/会议|预约|开会|面试/],['photo',/摄影|拍照|照片/],['coffee',/咖啡/],
    ['meal',/晚饭|午饭|聚餐/]
  ];
  function suggest(text) { return rules.find(([,re])=>re.test(text))?.[0] || ''; }
  const shades = {alert:'rose', gift:'rose', parcel:'amber', coffee:'amber', meal:'amber',
    cart:'mint', home:'mint', tools:'mint', case:'blue', code:'blue', calendar:'blue', trip:'blue'};
  return {groups, draw, suggest, label:key=>shapes[key]?.[0] || '图标', shade:key=>shades[key] || 'iris'};
})();
