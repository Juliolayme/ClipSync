// Example content. Nothing here is real.
const PAUSE = [[5, '5 phút'], [15, '15 phút'], [30, '30 phút'], [0, 'Đến khi bật lại']];
const clips = [
  {id: 1, kind: 'text', text: 'Số 12 ngõ 34 phố Đê La Thành, phường Ô Chợ Dừa, Hà Nội', from: 'here', when: '2 ngày trước', pinned: true},
  {id: 2, kind: 'text', text: 'Cảm ơn bạn đã liên hệ. Mình sẽ trả lời trong hôm nay, chậm nhất là sáng mai.', from: 'other', when: 'Hôm qua', pinned: true},
  {id: 3, kind: 'link', text: 'https://example.com/tin-tuc/gia-xang-hom-nay?utm_source=chia-se', from: 'other', when: 'Vừa xong'},
  {id: 4, kind: 'image', text: 'Ảnh 1920 × 1080', art: 1, from: 'here', when: '4 phút trước'},
  {id: 5, kind: 'text', text: 'Mua sữa, trứng, bánh mì và một bó rau muống', from: 'here', when: '12 phút trước'},
  {id: 6, kind: 'text', text: 'Họp lúc 9 giờ 30 sáng thứ Hai, phòng tầng 3. Nhớ mang bản in báo cáo tháng 12 và danh sách khách mời.', from: 'other', when: '38 phút trước'},
  {id: 7, kind: 'image', text: 'Ảnh 1284 × 960', art: 2, from: 'other', when: '1 giờ trước'},
  {id: 8, kind: 'text', text: 'Mã đơn hàng: DH-2027-0101', from: 'here', when: '2 giờ trước'},
  {id: 9, kind: 'link', text: 'https://example.com/ban-do/quan-com-tam', from: 'other', when: '3 giờ trước'},
];
const snippets = [
  {id: 1, title: 'Địa chỉ nhận hàng', text: 'Số 12 ngõ 34 phố Đê La Thành, phường Ô Chợ Dừa, Hà Nội'},
  {id: 2, title: 'Báo đã gửi hàng', text: 'Chào {tên khách}, đơn {mã đơn} đã được gửi ngày {ngày}.'},
  {id: 3, title: 'Hẹn trả lời', text: 'Cảm ơn bạn đã liên hệ. Mình sẽ trả lời trong hôm nay.'},
];
const devices = {
  phone: {id: 'phone', icon: 'phone', name: 'Điện thoại của An', kind: 'Android'},
  pc: {id: 'pc', icon: 'computer', name: 'Máy tính ở nhà', kind: 'Windows'},
  lap: {id: 'lap', icon: 'computer', name: 'Laptop công ty', kind: 'Windows'},
};
const picked = [
  {name: 'Báo cáo tháng 12.pdf', size: 2.4, icon: 'file'},
  {name: 'Ảnh sinh nhật.jpg', size: 3.8, icon: 'image'},
  {name: 'Danh sách khách mời.xlsx', size: 0.3, icon: 'file'},
];
const SETTINGS = {
  send: ['Gửi từ máy này', 'Cho phép máy gửi sang thiết bị khác của bạn.', true],
  receive: ['Nhận về máy này', 'Nội dung bạn chép ở thiết bị khác sẽ vào bảng nhớ tạm.', true],
  images: ['Gửi ảnh', '', true],
  history: ['Lưu lịch sử', 'Chỉ lưu trên máy này và đã được mã hóa.', true],
  pins: ['Đồng bộ mục đã ghim', '', false],
  files: ['Nhận tệp từ thiết bị của bạn', 'Tệp tự lưu vào máy và không bao giờ tự mở.', true],
  news: ['Báo khi có bản mới', '', true],
};
