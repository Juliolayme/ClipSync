"""Made-up texts for the reading trial: nobody's real names, numbers or messages.

Each text is a list of lines. "|" splits a line into columns: label left, value right.
TRIAL is what the numbers are measured on. PRACTICE is for choosing how a picture is prepared
beforehand, so that the trial stays unseen.
"""

SCREENS = [
    ("settings", ["Cài đặt chung", "Khởi động cùng Windows", "Hiện thông báo khi nhận được tệp",
                  "Ngôn ngữ: Tiếng Việt", "Tự động xóa lịch sử sau 30 ngày", "Kiểm tra bản cập nhật mỗi ngày",
                  "Thư mục lưu tệp: D:\\Tài liệu\\Nhận về", "Giới hạn kích thước mỗi lần gửi: 100 MB",
                  "Mọi thay đổi được lưu ngay.", "Khôi phục mặc định"]),
    ("article", ["Mùa nước nổi ở đồng bằng sông Cửu Long",
                 "Cứ đến khoảng tháng tám âm lịch, nước từ thượng nguồn đổ về làm ngập những cánh đồng vừa gặt xong. "
                 "Người dân quen gọi đó là mùa nước nổi. Nước mang theo phù sa, cá linh và bông điên điển vàng rực "
                 "hai bên bờ kênh.",
                 "Những năm gần đây lũ về muộn và thấp hơn trước. Nhiều hộ đã chuyển sang trồng sen, nuôi vịt chạy "
                 "đồng hoặc đón khách du lịch để có thêm thu nhập trong lúc chờ vụ mới."]),
    ("table", ["Mặt hàng|Số lượng|Đơn giá", "Gạo thơm túi 5 kg|12|145.000", "Nước mắm chai 750 ml|24|68.500",
               "Đường trắng gói 1 kg|30|27.000", "Bột giặt túi 3 kg|8|119.000", "Dầu ăn can 5 lít|6|265.000",
               "Mì gói thùng 30 gói|15|112.000"]),
    ("email", ["Chủ đề: Lịch họp phụ huynh cuối học kỳ I", "Kính gửi quý phụ huynh lớp 7A3,",
               "Nhà trường trân trọng kính mời quý phụ huynh đến dự buổi họp vào lúc 8 giờ sáng Chủ nhật, "
               "ngày 10 tháng 1, tại phòng 204, dãy nhà B.",
               "Nội dung gồm kết quả học tập, kế hoạch học kỳ II và các khoản đóng góp tự nguyện.",
               "Nếu không thể tham dự, xin quý vị vui lòng báo trước cho giáo viên chủ nhiệm.", "Trân trọng,",
               "Ban giám hiệu"]),
    ("order", ["Đơn hàng #DH-48271", "Trạng thái: Đang giao hàng", "Dự kiến giao: Thứ Sáu, 15 tháng 1",
               "Người nhận: Đỗ Thị Mỹ Duyên", "Địa chỉ: 27/5 đường Nguyễn Thượng Hiền, phường 6",
               "Bình giữ nhiệt inox 500 ml, màu xanh rêu", "Ốp lưng điện thoại chống sốc",
               "Tạm tính: 389.000 đ", "Phí vận chuyển: 22.000 đ", "Tổng cộng: 411.000 đ",
               "Thanh toán khi nhận hàng"]),
    ("dialog", ["Không thể kết nối tới máy chủ", "Hãy kiểm tra mạng Wi-Fi hoặc địa chỉ máy chủ rồi thử lại.",
                "Mã lỗi: 0x80072EE7", "Nếu bạn vừa đổi bộ phát Wi-Fi, địa chỉ của máy tính có thể đã thay đổi.",
                "Thử lại", "Đóng"]),
    ("code", ["# Tính tổng tiền sau khi giảm giá", "def tong_tien(gia, giam):",
              "    # giam là phần trăm, ví dụ 15", "    if giam < 0 or giam > 100:",
              "        raise ValueError(\"Phần trăm không hợp lệ\")", "    return gia * (100 - giam) / 100",
              "print(\"Phải trả:\", tong_tien(250000, 15))"]),
    ("weather", ["Thời tiết Đà Lạt", "Hôm nay nhiều mây, chiều có mưa rào", "Nhiệt độ thấp nhất 14 độ, cao nhất 22 độ",
                 "Độ ẩm 87%", "Gió đông bắc 12 km/giờ", "Khả năng mưa: 70%", "Ngày mai trời quang, sáng sớm có sương mù"]),
    ("english", ["Release notes", "The new version keeps your clipboard history encrypted on this computer.",
                 "Files larger than 100 MB are sent directly between your devices.",
                 "Fixed: the window opened behind other programs.", "Phiên bản mới giữ lịch sử đã mã hóa trên máy này.",
                 "Đã sửa lỗi cửa sổ mở phía sau chương trình khác."]),
    ("recipe", ["Cách nấu canh chua cá lóc", "Nguyên liệu: một con cá lóc khoảng 700 g, me chua, thơm, cà chua, đậu bắp, "
                "bạc hà, giá, ngò gai và rau om.",
                "Bước 1: Làm sạch cá, cắt khúc rồi ướp với chút nước mắm và tiêu.",
                "Bước 2: Phi thơm tỏi, đổ khoảng 1,5 lít nước, dằm me lấy nước cốt cho vào nồi.",
                "Bước 3: Nước sôi thì thả cá, hớt bọt, nêm đường và muối cho vừa ăn.",
                "Bước 4: Cho rau vào sau cùng, tắt bếp và rắc rau om."]),
    ("phone settings", ["Cài đặt", "Mạng và Internet", "Thiết bị đã kết nối", "Ứng dụng", "Thông báo", "Pin và hiệu suất",
                        "Còn 63%, đủ dùng đến khoảng 21:40", "Bộ nhớ", "Đã dùng 71 GB trong tổng số 128 GB",
                        "Âm thanh và chế độ rung", "Màn hình", "Bảo mật và quyền riêng tư"]),
    ("phone note", ["Việc cần làm cuối tuần", "Mua thuốc cho mẹ ở nhà thuốc đầu ngõ", "Đưa xe đi thay nhớt",
                    "Gọi thợ sửa vòi nước nhà tắm", "Trả sách thư viện trước thứ Hai", "Gói quà sinh nhật bé Khuê",
                    "Đặt vé tàu về Quảng Ngãi", "Nhắc cả nhà chụp ảnh thẻ"]),
    ("phone news", ["Hà Nội mở thêm ba tuyến xe buýt điện",
                    "Từ đầu tháng sau, ba tuyến xe buýt điện mới sẽ nối khu vực phía tây với trung tâm thành phố. "
                    "Mỗi tuyến có khoảng 20 xe, chạy từ 5 giờ đến 22 giờ 30.",
                    "Giá vé lượt dự kiến giữ nguyên. Học sinh, sinh viên và người cao tuổi tiếp tục được giảm giá "
                    "khi dùng vé tháng."]),
    ("phone ticket", ["Vé xe khách", "Bến xe Miền Đông Mới đi Buôn Ma Thuột", "Khởi hành: 21:30, 08/01/2027",
                      "Số ghế: B12, tầng dưới", "Biển số xe: 47B-018.36", "Giá vé: 320.000 đồng",
                      "Quý khách vui lòng có mặt trước giờ khởi hành 30 phút.", "Hành lý miễn cước: 20 kg"]),
]

CHATS = [
    ("chat family", ["<Tối nay cả nhà ăn cơm lúc mấy giờ vậy mẹ?", ">Khoảng bảy giờ con nhé, chờ ba con đi làm về",
                     "<Dạ, để con ghé chợ mua thêm rau muống với đậu hũ", ">Mua giúp mẹ chai nước tương nữa",
                     "<Con nhớ rồi ạ", ">Đi đường cẩn thận, trời sắp mưa đó"]),
    ("chat work", ["<Anh ơi, bản vẽ tầng ba khách yêu cầu sửa lại cầu thang", ">Ừ, em gửi file mới nhất cho anh xem",
                   "<Em gửi qua thư rồi, tên là Bản vẽ sửa lần 4", ">Anh thấy rồi, chiều nay hai giờ mình họp nhanh nhé",
                   "<Dạ được, em báo thêm chị Hạnh bên kết cấu", ">Tốt quá, cảm ơn em"]),
    ("chat trip", ["<Mấy đứa chốt đi Phú Yên hay Quy Nhơn?", ">Mình nghiêng về Quy Nhơn, vé tàu rẻ hơn",
                   "<Khách sạn gần biển còn ba phòng, 650.000 một đêm", ">Đặt luôn đi, để muộn là hết đấy",
                   "<Mỗi người chuyển trước 500 nghìn nha", ">Oke, tối mình chuyển"]),
    ("chat shop", ["<Shop ơi, áo khoác màu be còn cỡ L không ạ?", ">Dạ còn bạn nhé, giá đang giảm còn 279.000 đồng",
                   "<Mình cao 1m68 nặng 60 ký thì mặc vừa không?", ">Dạ vừa đẹp luôn ạ, không vừa được đổi trong 7 ngày",
                   "<Vậy cho mình đặt một cái", ">Bạn cho shop xin tên, số điện thoại và địa chỉ nhé"]),
    ("chat school", ["<Bài tập Toán trang mấy vậy cậu?", ">Trang 87, bài 3 đến bài 6",
                     "<Câu c bài 5 khó quá, tớ giải mãi không ra", ">Cậu đặt ẩn phụ thử xem, tớ làm vậy đó",
                     "<À hiểu rồi, đúng là dễ hơn hẳn", ">Mai kiểm tra 15 phút môn Sử nữa đấy"]),
    ("chat repair", ["<Máy giặt nhà em kêu to lúc vắt, anh xem giúp được không?", ">Chị dùng loại cửa trước hay cửa trên?",
                     "<Cửa trước, mua được bốn năm rồi", ">Có thể hỏng bạc đạn, sáng mai em qua kiểm tra",
                     "<Khoảng chín giờ nhé, nhà ở cuối hẻm bên phải", ">Vâng, phí kiểm tra là 100.000 đồng ạ"]),
    ("chat english", ["<Are you coming to the meeting this afternoon?", ">Yes, I will be there at two o'clock",
                      "<Great, please bring the printed contract", ">Mình in hai bản, một bản có chữ ký rồi",
                      "<Perfect, thank you so much", ">Không có gì, hẹn gặp bạn ở sảnh"]),
    ("chat doctor", ["<Em đặt lịch khám răng cho cháu vào thứ Bảy được không ạ?", ">Dạ thứ Bảy còn khung 9 giờ 15 và 10 giờ",
                     "<Cho em khung 10 giờ, cháu tên là Gia Huy", ">Phòng khám đã ghi nhận, chị đến sớm mười phút nhé",
                     "<Có cần nhịn ăn gì trước không chị?", ">Không cần chị ạ, cháu ăn sáng bình thường"]),
]

RECEIPTS = [
    ("electricity bill", ["HÓA ĐƠN TIỀN ĐIỆN", "Kỳ hóa đơn: Tháng 12/2026", "Khách hàng: Lương Thị Bích Ngọc",
                          "Mã khách hàng: PB0204 7731 095", "Chỉ số cũ|18.452", "Chỉ số mới|18.731",
                          "Điện tiêu thụ (kWh)|279", "Tiền điện chưa thuế|612.480", "Thuế GTGT 8%|48.998",
                          "Tổng cộng tiền thanh toán|661.478", "Hạn thanh toán: 15/01/2027"]),
    ("coffee shop", ["TIỆM CÀ PHÊ GÓC PHỐ", "Phiếu tính tiền số 0173", "Bàn 6 - Giờ vào 14:22", "Cà phê sữa đá|2|58.000",
                     "Trà đào cam sả|1|45.000", "Bánh chuối nướng|1|32.000", "Cộng|135.000", "Giảm giá thành viên|13.500",
                     "Phải trả|121.500", "Cảm ơn quý khách, hẹn gặp lại!"]),
    ("supermarket", ["SIÊU THỊ HƯƠNG LÚA", "Quầy 04 - Thu ngân: Thảo", "Sữa tươi không đường 1 lít|3|107.400",
                     "Trứng gà hộp 10 quả|2|69.800", "Thịt ba chỉ 0,85 kg|1|144.500", "Rau cải ngọt 500 g|2|25.000",
                     "Khăn giấy ướt|1|38.900", "Tổng tiền hàng|385.600", "Tiền khách đưa|400.000", "Tiền trả lại|14.400"]),
    ("garage", ["PHIẾU SỬA CHỮA XE MÁY", "Biển số: 59X2-441.07", "Thay nhớt máy|1|120.000", "Thay bố thắng sau|1|95.000",
                "Vá vỏ xe|1|30.000", "Công kiểm tra tổng quát|1|50.000", "Thành tiền|295.000",
                "Bằng chữ: Hai trăm chín mươi lăm nghìn đồng", "Bảo hành phụ tùng 3 tháng"]),
    ("water bill", ["CẤP NƯỚC SÔNG TRÀ", "Giấy báo tiền nước tháng 11", "Tên: Huỳnh Văn Lộc", "Khối lượng (m³)|23",
                    "Tiền nước|184.300", "Phí bảo vệ môi trường|18.430", "Thuế|9.215", "Tổng số tiền|211.945",
                    "Vui lòng thanh toán trước ngày 25 để tránh gián đoạn."]),
    ("pharmacy", ["NHÀ THUỐC AN KHANG PHÚC", "Khẩu trang y tế hộp 50 cái|1|42.000", "Nước muối sinh lý 500 ml|3|24.000",
                  "Băng cá nhân gói 20 miếng|2|30.000", "Nhiệt kế điện tử|1|89.000", "Tổng cộng|185.000",
                  "Ngày 28/12/2026 19:05", "Hàng đã mua được đổi trong vòng 3 ngày."]),
]

PAGES = [
    ("notice", ["THÔNG BÁO", "Về việc tạm ngừng cung cấp nước để súc rửa đường ống",
                "Kính gửi: Các hộ dân thuộc tổ 14, khu phố 3",
                "Để bảo đảm chất lượng nước sinh hoạt, Xí nghiệp sẽ tiến hành súc rửa tuyến ống chính từ 22 giờ ngày 12 "
                "đến 4 giờ ngày 13 tháng 1. Trong thời gian này, nước có thể yếu hoặc ngừng hẳn ở các hộ cuối nguồn.",
                "Đề nghị quý khách hàng chủ động dự trữ nước. Khi có nước trở lại, nước có thể hơi đục trong vài phút "
                "đầu, xin xả bỏ cho đến khi nước trong.", "Rất mong quý khách hàng thông cảm."]),
    ("minutes", ["BIÊN BẢN HỌP TỔ DÂN PHỐ", "Buổi họp bắt đầu lúc 19 giờ 30 tại nhà sinh hoạt cộng đồng, có mặt 46 hộ.",
                 "1. Ông tổ trưởng báo cáo tình hình an ninh trật tự trong quý vừa qua. Không xảy ra vụ việc nghiêm trọng, "
                 "có hai trường hợp gây ồn ào về khuya đã được nhắc nhở.",
                 "2. Bà con thống nhất lắp thêm sáu bóng đèn chiếu sáng ở ngõ 82, kinh phí do các hộ tự nguyện đóng góp.",
                 "3. Vệ sinh chung vào sáng thứ Bảy đầu tiên hằng tháng.", "Buổi họp kết thúc lúc 21 giờ cùng ngày."]),
    ("letter", ["Cộng hòa xã hội chủ nghĩa Việt Nam", "Độc lập - Tự do - Hạnh phúc", "ĐƠN XIN NGHỈ PHÉP",
                "Tôi là nhân viên phòng Kế hoạch, làm đơn này kính đề nghị được nghỉ phép năm ngày, từ ngày 18 đến hết "
                "ngày 22 tháng 1, để về quê giải quyết việc gia đình.",
                "Trong thời gian nghỉ, tôi đã bàn giao công việc cho đồng nghiệp cùng phòng và vẫn giữ liên lạc qua điện "
                "thoại khi cần thiết.", "Kính mong ban lãnh đạo xem xét, chấp thuận. Tôi xin chân thành cảm ơn."]),
    ("textbook", ["Bài 12. Sự bay hơi và sự ngưng tụ",
                  "Khi để một chậu nước ngoài trời nắng, mực nước trong chậu giảm dần dù không ai múc ra. Nước đã chuyển "
                  "từ thể lỏng sang thể hơi. Hiện tượng đó gọi là sự bay hơi.",
                  "Tốc độ bay hơi phụ thuộc vào nhiệt độ, gió và diện tích mặt thoáng. Quần áo phơi ở nơi có nắng và gió "
                  "thì khô nhanh hơn khi phơi trong bóng râm.",
                  "Câu hỏi: Vì sao vào những buổi sáng mùa đông, ta thường thấy hơi nước đọng thành giọt trên cửa kính?"]),
    ("story", ["Con mèo già của ngoại nằm cuộn tròn bên bậu cửa, mắt lim dim nhìn ra khoảng sân ướt nước. Mưa từ sáng đến "
               "giờ chưa dứt. Mùi khói bếp quyện với mùi lá chuối tươi khiến căn nhà nhỏ ấm hẳn lên.",
               "Ngoại ngồi têm trầu, thỉnh thoảng lại ngước lên hỏi: \"Bao giờ thì chuyến đò cuối cập bến hả con?\" Tôi "
               "bảo chắc còn lâu, nước đang lớn. Ngoại gật đầu, khẽ kéo chiếc khăn rằn trên vai.",
               "Những chiều như thế, thời gian dường như trôi chậm lại, đủ để người ta nhớ kỹ từng tiếng động."]),
    ("rules", ["NỘI QUY PHÒNG ĐỌC", "Điều 1. Bạn đọc xuất trình thẻ còn hạn khi vào phòng.",
               "Điều 2. Để túi xách, áo mưa và đồ uống ở tủ ngoài cửa.",
               "Điều 3. Mỗi lượt được mượn tối đa ba cuốn, trả đúng chỗ sau khi dùng.",
               "Điều 4. Không viết, gạch xóa hoặc gấp trang sách.",
               "Điều 5. Giữ yên lặng, chuyển điện thoại sang chế độ rung.",
               "Điều 6. Làm mất hoặc hư hỏng sách phải bồi thường theo giá bìa hiện hành.",
               "Phòng đọc mở cửa từ 7 giờ 30 đến 17 giờ, nghỉ chiều Chủ nhật."]),
    ("report", ["Báo cáo kết quả trồng cây xanh năm 2026",
                "Trong năm, đơn vị đã trồng mới 1.240 cây, đạt 103% kế hoạch. Tỷ lệ cây sống sau sáu tháng là 91,5%, cao "
                "hơn năm trước 4,2 điểm phần trăm.",
                "Khó khăn chủ yếu là đợt nắng nóng kéo dài trong tháng 5 khiến lượng nước tưới tăng gần gấp đôi. Một số "
                "tuyến đường đang sửa vỉa hè nên phải lùi lịch trồng sang quý IV.",
                "Kiến nghị bổ sung hai xe bồn và ưu tiên giống cây chịu hạn như bằng lăng, giáng hương, lộc vừng."]),
]

PHOTOS = [
    ("sign", ["CỬA HÀNG NGHỈ TẾT", "Từ 27 tháng Chạp đến hết mùng 6", "Mở cửa lại sáng mùng 7",
              "Kính chúc quý khách năm mới an khang, thịnh vượng"]),
    ("menu", ["THỰC ĐƠN BUỔI SÁNG", "Phở bò tái nạm|55.000", "Bún riêu cua|45.000", "Cơm tấm sườn bì chả|50.000",
              "Hủ tiếu Nam Vang|48.000", "Bánh cuốn chả lụa|40.000", "Sữa đậu nành nóng|15.000"]),
    ("label", ["Hướng dẫn bảo quản", "Để nơi khô ráo, thoáng mát, tránh ánh nắng trực tiếp.",
               "Sau khi mở nắp, giữ trong ngăn mát tủ lạnh và dùng hết trong 5 ngày.", "Lắc đều trước khi uống.",
               "Hạn sử dụng: xem dưới đáy hộp"]),
    ("board", ["Lịch trực nhật tuần 18", "Thứ Hai: Tổ 1 quét lớp, Tổ 2 lau bảng", "Thứ Ba: Tổ 3 tưới cây",
               "Thứ Tư: Tổ 4 đổ rác", "Thứ Năm: Tổ 1 và Tổ 3 kê bàn ghế", "Thứ Sáu: Cả lớp tổng vệ sinh"]),
    ("page photo", ["Muốn nhào bột không dính tay, hãy cho nước từ từ và để bột nghỉ khoảng hai mươi phút. Bột nghỉ đủ sẽ "
                    "mềm, dẻo và dễ cán mỏng.", "Nếu trời lạnh, đậy thau bằng khăn ẩm rồi đặt gần bếp cho bột nở đều."]),
]

PRACTICE = {
    "screens": [
        ("p files", ["Tải về", "Hợp đồng thuê nhà bản cuối.pdf", "Ảnh chụp lớp mẫu giáo.zip", "Bảng lương quý III.xlsx",
                     "Đã sửa đổi lúc 16:05 hôm qua", "Dung lượng: 3,4 MB", "Mở thư mục chứa tệp", "Đổi tên", "Xóa vĩnh viễn"]),
        ("p blog", ["Tập chạy bộ cho người mới",
                    "Tuần đầu tiên bạn chỉ nên chạy xen kẽ đi bộ, mỗi buổi khoảng hai mươi lăm phút. Đừng cố chạy nhanh, "
                    "hãy giữ nhịp thở sao cho vẫn nói chuyện được. Giày vừa chân quan trọng hơn giày đắt tiền."]),
        ("p stock", ["Tên hàng|Tồn kho|Giá bán", "Bút bi xanh|340|4.500", "Vở kẻ ngang 200 trang|125|18.000",
                     "Thước kẻ dẻo 20 cm|76|7.000", "Hộp màu sáp 24 cây|41|62.000"]),
        ("p phone", ["Hộp thư", "Bưu cục Tân Phú: Kiện hàng của bạn đã đến nơi", "Thư viện: Sách sắp quá hạn hai ngày",
                     "Khuyến mãi cuối năm giảm đến một nửa", "Nhật ký cuộc gọi nhỡ", "Đánh dấu đã đọc tất cả"]),
    ],
    "chats": [
        ("p chat a", ["<Chị ơi mai em xin đến trễ ba mươi phút được không?", ">Được em, nhớ ghi vào sổ giúp chị nhé",
                      "<Dạ, em cảm ơn chị nhiều", ">Ghé lấy luôn thùng giấy ở quầy lễ tân"]),
        ("p chat b", ["<Ông nội hỏi bao giờ con về thăm", ">Chắc giữa tháng sau, con được nghỉ bốn hôm",
                      "<Nhớ mang áo ấm, ngoài này rét lắm", ">Vâng ạ, con gửi trước ít trái cây nhé"]),
    ],
    "receipts": [
        ("p stationery", ["VĂN PHÒNG PHẨM TRÚC XANH", "Giấy in A4 500 tờ|2|156.000", "Kẹp bướm hộp nhỏ|3|21.000",
                          "Bìa còng 7 phân|4|128.000", "Tổng cộng|305.000", "Đã nhận đủ tiền, ngày 09/11/2026"]),
        ("p noodle", ["QUÁN MÌ QUẢNG CÔ BA", "Mì Quảng ếch|2|110.000", "Nước sâm lạnh|2|24.000", "Khăn lạnh|2|6.000",
                      "Phải trả|140.000", "Xin cảm ơn và hẹn gặp lại"]),
    ],
    "pages": [
        ("p guide", ["HƯỚNG DẪN SỬ DỤNG NỒI CƠM ĐIỆN", "Lau khô mặt ngoài của lòng nồi trước khi đặt vào. Không vo gạo trực "
                     "tiếp trong lòng nồi để tránh làm trầy lớp chống dính.",
                     "Khi cơm chín, đèn chuyển sang chế độ giữ ấm. Nên ủ thêm mười phút rồi xới đều cho hạt cơm tơi."]),
        ("p history", ["Chợ nổi hình thành từ khi đường bộ còn thưa thớt, ghe xuồng là phương tiện chính. Mỗi ghe treo món "
                       "hàng mình bán lên một cây sào cao để người mua nhìn thấy từ xa.",
                       "Ngày nay chợ thưa dần, nhưng tiếng máy nổ và tiếng rao vẫn rộn ràng vào lúc tờ mờ sáng."]),
    ],
    "photos": [
        ("p poster", ["LỚP HỌC VẼ MIỄN PHÍ", "Dành cho thiếu nhi từ 6 đến 11 tuổi", "Sáng thứ Bảy hằng tuần, tại đình làng",
                      "Đăng ký ở phòng văn hóa xã"]),
        ("p shelf", ["Mật ong rừng|180.000", "Hạt điều rang muối|95.000", "Trà sen Tây Hồ|240.000", "Kẹo lạc giòn|35.000"]),
    ],
}
