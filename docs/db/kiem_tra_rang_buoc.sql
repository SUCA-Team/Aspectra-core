-- Kiểm tra các ràng buộc của schema.sql trên dữ liệu mẫu. Mỗi khối "phải bị từ chối" in ra OK nếu CSDL chặn đúng.
\set ON_ERROR_STOP 1
\pset tuples_only on
SET client_min_messages = notice;
INSERT INTO aspects VALUES ('BATTERY','Pin',3),('CAMERA','Camera',5);
INSERT INTO users (email,password_hash,full_name,role) VALUES ('a@x.vn','h','Người mua A','buyer'),('b@x.vn','h','Người mua B','buyer'),('nv@x.vn','h','Nhân viên','sales_staff');
INSERT INTO brands (name) VALUES ('Samsung');
INSERT INTO products (brand_id,sku,name,price,data_group,stock) VALUES (1,'SS-A51-128','Galaxy A51',6000000,'A',1),(1,'SS-A71-128','Galaxy A71',8000000,'A',5);
INSERT INTO orders (code,user_id,idempotency_key,status,payment_method,subtotal,shipping_fee,total,recipient_name,phone,address)
  VALUES ('DH0001',1,'11111111-1111-1111-1111-111111111111','delivered','cod',6000000,30000,6030000,'A','090','HCM');
INSERT INTO order_items (order_id,product_id,product_name,unit_price,quantity) VALUES (1,1,'Galaxy A51',6000000,1);
INSERT INTO payments (order_id,amount,status,completed_at) VALUES (1,6030000,'succeeded',now());
INSERT INTO reviews (product_id,order_item_id,source,content,star) VALUES (1,1,'user','pin trâu',5);
INSERT INTO reviews (product_id,source,source_ref,content,star) VALUES (2,'visfd','train:12','camera đẹp',4);
INSERT INTO model_versions (name,encoder,artifact_path,temperature,tau,others_threshold,status,approved_at) VALUES ('m1','phobert-base-v2','/models/m1',1.3,0.7,0.5,'active',now());
INSERT INTO analysis_runs (model_version_id,full_rerun,status,finished_at,published_at) VALUES (1,true,'published',now(),now());

CREATE FUNCTION expect_fail(label text, stmt text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  BEGIN EXECUTE stmt;
  EXCEPTION WHEN check_violation OR unique_violation OR foreign_key_violation OR not_null_violation OR insufficient_privilege THEN
    RAISE NOTICE 'OK  bị từ chối: % (%)', label, SQLERRM; RETURN;
  END;
  RAISE EXCEPTION 'LỖI: không bị từ chối: %', label;
END $$;

SELECT expect_fail('tồn kho âm', $q$UPDATE products SET stock = stock - 2 WHERE id = 1$q$);
SELECT expect_fail('giỏ hàng số lượng 0', $q$INSERT INTO cart_items (user_id,product_id,quantity) VALUES (1,2,0)$q$);
SELECT expect_fail('tổng tiền sai', $q$INSERT INTO orders (code,user_id,idempotency_key,status,payment_method,subtotal,shipping_fee,total,recipient_name,phone,address) VALUES ('DH2',1,gen_random_uuid(),'pending_confirmation','cod',100,10,999,'A','0','x')$q$);
SELECT expect_fail('gửi lặp cùng khóa chống trùng', $q$INSERT INTO orders (code,user_id,idempotency_key,status,payment_method,subtotal,shipping_fee,total,recipient_name,phone,address) VALUES ('DH3',1,'11111111-1111-1111-1111-111111111111','pending_confirmation','cod',100,10,110,'A','0','x')$q$);
SELECT expect_fail('COD ở trạng thái chờ thanh toán', $q$INSERT INTO orders (code,user_id,idempotency_key,status,payment_method,subtotal,shipping_fee,total,recipient_name,phone,address) VALUES ('DH4',1,gen_random_uuid(),'pending_payment','cod',100,10,110,'A','0','x')$q$);
SELECT expect_fail('hủy đơn không có lý do', $q$UPDATE orders SET status = 'cancelled' WHERE id = 1$q$);
SELECT expect_fail('thanh toán thành công lần hai', $q$INSERT INTO payments (order_id,amount,status,completed_at) VALUES (1,6030000,'succeeded',now())$q$);
SELECT expect_fail('đánh giá lần hai cho cùng dòng đơn', $q$INSERT INTO reviews (product_id,order_item_id,source,content,star) VALUES (1,1,'user','lần hai',4)$q$);
INSERT INTO orders (code,user_id,idempotency_key,status,payment_method,subtotal,shipping_fee,total,recipient_name,phone,address)
  VALUES ('DH0002',2,gen_random_uuid(),'delivered','cod',8000000,30000,8030000,'B','091','HN');
INSERT INTO order_items (order_id,product_id,product_name,unit_price,quantity) SELECT id,2,'Galaxy A71',8000000,1 FROM orders WHERE code='DH0002';
SELECT expect_fail('đánh giá gắn sai sản phẩm của dòng đơn', $q$INSERT INTO reviews (product_id,order_item_id,source,content,star) SELECT 1,id,'user','sai máy',4 FROM order_items WHERE product_id=2$q$);
SELECT expect_fail('đánh giá của người dùng không gắn đơn', $q$INSERT INTO reviews (product_id,source,content,star) VALUES (1,'user','không mua',5)$q$);
SELECT expect_fail('số sao 6', $q$INSERT INTO reviews (product_id,source,source_ref,content,star) VALUES (1,'visfd','train:1','x',6)$q$);
SELECT expect_fail('hai mô hình cùng hoạt động', $q$INSERT INTO model_versions (name,encoder,artifact_path,temperature,tau,others_threshold,status,approved_at) VALUES ('m2','x','/m2',1,0.5,0.5,'active',now())$q$);
SELECT expect_fail('hai lượt chạy cùng được công bố', $q$INSERT INTO analysis_runs (model_version_id,full_rerun,status,finished_at,published_at) VALUES (1,true,'published',now(),now())$q$);
SELECT expect_fail('n_total không khớp', $q$INSERT INTO product_aspect_summary VALUES (1,1,'BATTERY',3,1,0,5,0.6,'none')$q$);
SELECT expect_fail('độ tin cậy ngoài [0, 1]', $q$INSERT INTO analysis_results (run_id,review_id,is_others,truncated) VALUES (1,1,false,false); INSERT INTO aspect_sentiments VALUES (currval('analysis_results_id_seq'),'BATTERY','positive',1.2,false)$q$);
-- Khu quản trị và hỗ trợ (bổ sung)
INSERT INTO audit_logs (actor_id,action,target_type,target_id) VALUES (3,'approve_model','model_version',1);
SELECT expect_fail('sửa nhật ký thao tác', $q$UPDATE audit_logs SET action = 'x'$q$);
SELECT expect_fail('xóa nhật ký thao tác', $q$DELETE FROM audit_logs$q$);
SELECT expect_fail('xóa sạch nhật ký thao tác', $q$TRUNCATE audit_logs$q$);
SELECT expect_fail('biến động tồn kho bằng 0', $q$INSERT INTO inventory_movements (product_id,quantity,reason,actor_id) VALUES (1,0,'stocktake',3)$q$);
SELECT expect_fail('điều chỉnh tồn kho tay không có người thực hiện', $q$INSERT INTO inventory_movements (product_id,quantity,reason) VALUES (1,-1,'damage')$q$);
SELECT expect_fail('trừ tồn do đặt hàng mà không gắn đơn', $q$INSERT INTO inventory_movements (product_id,quantity,reason,actor_id) VALUES (1,-1,'order',1)$q$);
INSERT INTO review_aspect_feedback (review_id,aspect_code,polarity,model_polarity,model_confidence) VALUES (1,'BATTERY','neutral','positive',0.91);
SELECT expect_fail('người viết sửa cùng khía cạnh lần hai', $q$INSERT INTO review_aspect_feedback (review_id,aspect_code,polarity) VALUES (1,'BATTERY','negative')$q$);
SELECT expect_fail('bỏ khía cạnh mà mô hình không nhận ra', $q$INSERT INTO review_aspect_feedback (review_id,aspect_code) VALUES (1,'CAMERA')$q$);
SELECT expect_fail('yêu cầu hỗ trợ nêu đơn của người khác', $q$INSERT INTO support_tickets (code,user_id,order_id,topic,content,contact_email) SELECT 'HT0001',1,id,'Đơn hàng','máy lỗi','a@x.vn' FROM orders WHERE code='DH0002'$q$);
SELECT expect_fail('đóng yêu cầu khi chưa phản hồi', $q$INSERT INTO support_tickets (code,user_id,topic,content,contact_email,status) VALUES ('HT0002',1,'Sản phẩm','pin yếu','a@x.vn','closed')$q$);
SELECT expect_fail('lượt chạy theo lịch đi qua bước chờ duyệt', $q$INSERT INTO analysis_runs (model_version_id,status,finished_at) VALUES (1,'pending_publish',now())$q$);
SELECT expect_fail('tỉ lệ theo dõi vượt 1', $q$INSERT INTO run_metrics (run_id,metric_code,value,sample_size) VALUES (1,'below_tau_rate',1.4,500)$q$);
SELECT expect_fail('bật cờ vượt ngưỡng mà không lưu ngưỡng', $q$INSERT INTO run_metrics (run_id,metric_code,value,baseline,sample_size,flagged) VALUES (1,'prediction_psi',0.31,0,500,true)$q$);
-- Lịch chạy batch và tham số làm mịn (bổ sung)
INSERT INTO batch_schedule (id, enabled, interval_days, run_time, next_run_at, set_by) VALUES (1, true, 1, '02:00', now() + interval '1 day', 3);
SELECT expect_fail('thêm dòng lịch thứ hai', $q$INSERT INTO batch_schedule (id) VALUES (2)$q$);
SELECT expect_fail('chu kỳ lịch bằng 0 ngày', $q$UPDATE batch_schedule SET interval_days = 0$q$);
SELECT expect_fail('bật lịch khi chưa có lần chạy kế tiếp', $q$UPDATE batch_schedule SET next_run_at = NULL$q$);
SELECT expect_fail('tỉ lệ khen cộng tỉ lệ chê vượt 1', $q$INSERT INTO aspect_priors (aspect_code,p_global,c_value,p_global_neg) VALUES ('BATTERY',0.7,8,0.4)$q$);
-- Mã sản phẩm, phiên bản mô hình và hoàn tiền (bổ sung)
SELECT expect_fail('mã sản phẩm trùng', $q$INSERT INTO products (brand_id,sku,name,price,data_group) VALUES (1,'SS-A51-128','Galaxy A51 bản 2',6000000,'A')$q$);
SELECT expect_fail('danh sách ảnh không phải mảng', $q$UPDATE products SET images = '{"a": 1}' WHERE id = 1$q$);
INSERT INTO model_versions (name,encoder,artifact_path,temperature,tau,others_threshold,metrics) VALUES ('m3','phobert-base-v2','/models/m3',1.2,0.7,0.5,'{"ece": 0.04}');
SELECT expect_fail('hai ứng viên cùng lúc', $q$INSERT INTO model_versions (name,encoder,artifact_path,temperature,tau,others_threshold) VALUES ('m4','x','/m4',1,0.5,0.5)$q$);
UPDATE payments SET status = 'refund_pending' WHERE id = 1;
SELECT expect_fail('đánh dấu đã hoàn tiền mà không ghi người thực hiện', $q$UPDATE payments SET status = 'refunded', refunded_at = now() WHERE id = 1$q$);
UPDATE payments SET status = 'refunded', refunded_at = now(), refunded_by = 3, refund_note = 'Chuyển khoản lại' WHERE id = 1;
SELECT expect_fail('thanh toán thành công mới cho đơn đã hoàn tiền', $q$INSERT INTO payments (order_id,amount,status,completed_at) VALUES (1,6030000,'succeeded',now())$q$);
-- Truy vấn thống kê theo khía cạnh bằng mệnh đề FILTER (mục 5.2.3)
INSERT INTO analysis_results (run_id,review_id,is_others,truncated) VALUES (1,1,false,false),(1,2,false,false);
INSERT INTO aspect_sentiments VALUES (2,'BATTERY','positive',0.95,false),(3,'CAMERA','positive',0.62,true);
SELECT expect_fail('rà soát nhãn đã xác nhận mà không ghi thời điểm', $q$INSERT INTO label_reviews (result_id,aspect_code,source,status,reviewer_id) SELECT id,'BATTERY','below_tau','confirmed',3 FROM analysis_results WHERE review_id = 1 LIMIT 1$q$);
SELECT r.product_id, s.aspect_code,
       count(*) FILTER (WHERE s.polarity = 'positive') AS n_pos,
       count(*) FILTER (WHERE s.polarity = 'negative') AS n_neg,
       count(*) AS n_total
FROM aspect_sentiments s JOIN analysis_results a ON a.id = s.result_id JOIN reviews r ON r.id = a.review_id
WHERE a.run_id = 1 AND NOT s.below_tau GROUP BY 1, 2;
