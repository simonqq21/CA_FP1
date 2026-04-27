#pragma once

#include "hw_config_selector.h"
#include "mem_types.h"
#include <algorithm>
#include <array>
#include <systemc.h>
#include <vector>

/*
 * Router (full-duplex: send_fsm + recv_fsm)
 * ----------------------------------------------------------------------------
 * 【本版本重點】
 *  - multicast 改成「真正 multicast」：只送 1 個 is_mcast cmd + 只注入 1 份
 * payload
 *  - 不再在 Router 端展開成多次 unicast（不再複製 num 份 payload 進 NoC）
 *
 *  前提：你的 NoC.h 必須支援 is_mcast + mcast_dsts[]，並且會在 NoC
 * 內部複製投遞。
 */

template <typename T> class Router : public sc_core::sc_module {
public:
  sc_core::sc_in<bool> clk;

  // =========================================================================
  // Controller -> Router
  // =========================================================================
  sc_core::sc_in<bool> start;   // one-pulse
  sc_core::sc_in<bool> is_send; // 1=SEND, 0=RECV

  sc_core::sc_in<sc_dt::sc_uint<4>> src_buf;
  sc_core::sc_in<sc_dt::sc_uint<4>> dst_buf;
  sc_core::sc_in<sc_dt::sc_uint<16>> src_offset;
  sc_core::sc_in<sc_dt::sc_uint<16>> dst_offset;
  sc_core::sc_in<sc_dt::sc_uint<16>> length;

  // local coordinate
  sc_core::sc_in<sc_dt::sc_uint<5>> src_x;
  sc_core::sc_in<sc_dt::sc_uint<5>> src_y;

  // unicast dest coordinate
  sc_core::sc_in<sc_dt::sc_uint<5>> dst_x;
  sc_core::sc_in<sc_dt::sc_uint<5>> dst_y;

  // =========================================================================
  // Multicast extension (Controller -> Router)
  // =========================================================================
  static constexpr int MAX_MCAST_DESTS = 64;

  sc_core::sc_in<bool> is_mcast;
  sc_core::sc_in<sc_dt::sc_uint<7>> mcast_num;

  sc_core::sc_in<sc_dt::sc_uint<5>> mcast_dst_x[MAX_MCAST_DESTS];
  sc_core::sc_in<sc_dt::sc_uint<5>> mcast_dst_y[MAX_MCAST_DESTS];
  sc_core::sc_in<sc_dt::sc_uint<4>> mcast_dst_buf[MAX_MCAST_DESTS];
  sc_core::sc_in<sc_dt::sc_uint<16>> mcast_dst_offset[MAX_MCAST_DESTS];

  // =========================================================================
  // Busy/Done
  // =========================================================================
  sc_core::sc_out<bool> Router_send_busy;
  sc_core::sc_out<bool> Router_send_done;
  sc_core::sc_out<bool> Router_recv_busy;
  sc_core::sc_out<bool> Router_recv_done;

  // =========================================================================
  // RECV dst-buf handshake (Router -> Core_Controller)
  // =========================================================================
  sc_core::sc_out<sc_dt::sc_uint<4>> recv_dst_buf;
  sc_core::sc_out<bool> recv_dst_buf_valid;
  sc_core::sc_in<bool> recv_buf_grant;

  // =========================================================================
  // Local buffers
  // =========================================================================
  std::array<sc_core::sc_vector<sc_core::sc_signal<T>> *,
             ActiveHWConfig::NUM_BUFS>
      bufs;

  // shadow write (recv path writes shadow; Tcore commits later)
  std::array<std::vector<T> *, ActiveHWConfig::NUM_BUFS> shadow_bufs;

  // =========================================================================
  // NoC FIFOs
  // =========================================================================
  sc_core::sc_fifo_out<NocCmd<T>> Router_cmd_out;
  sc_core::sc_fifo_in<NocCmd<T>> Router_cmd_in;
  sc_core::sc_fifo_out<T> Router_data_out;
  sc_core::sc_fifo_in<T> Router_data_in;

  SC_HAS_PROCESS(Router);

  Router(sc_core::sc_module_name name) : sc_core::sc_module(name) {
    bufs.fill(nullptr);
    shadow_bufs.fill(nullptr);

    SC_THREAD(send_fsm);
    sensitive << clk.pos();

    SC_THREAD(recv_fsm);
    sensitive << clk.pos();
  }

private:
  static constexpr int NOC_LANES =
      (ActiveHWConfig::SRAM_DMA_WIDTH < ActiveHWConfig::NOC_LINK_WIDTH)
          ? ActiveHWConfig::SRAM_DMA_WIDTH
          : ActiveHWConfig::NOC_LINK_WIDTH;
  static std::size_t cfg_buf_size(std::size_t idx) {
    return static_cast<std::size_t>(ActiveHWConfig::BUF_SIZES[idx]);
  }
  static_assert(ActiveHWConfig::SRAM_DMA_WIDTH > 0,
                "SRAM_DMA_WIDTH must be > 0");
  static_assert(ActiveHWConfig::NOC_LINK_WIDTH > 0,
                "NOC_LINK_WIDTH must be > 0");
  static_assert(NOC_LANES > 0, "Router width must be > 0");
  // =========================================================================
  // SEND payload with cycle cost:
  //   - Each cycle inject up to NOC_LANES elements
  //   - If FIFO full, stop for this cycle and retry next cycle
  //   => If always writable: cycles = ceil(len / NOC_LANES)
  // =========================================================================
  void send_payload_chunked(sc_core::sc_vector<sc_core::sc_signal<T>> *src_vec,
                            uint16_t base, uint16_t len) {
    uint16_t i = 0;
    while (i < len) {
      // 1 cycle per burst (up to NOC_LANES flits)
      wait(clk.posedge_event());

      int sent = 0;
      while (sent < NOC_LANES && i < len) {
        T v = (*src_vec)[base + i].read();

        // non-blocking write: if can't write, count as backpressure (stall to
        // next cycle)
        if (Router_data_out.nb_write(v)) {
          ++i;
          ++sent;
        } else {
          break; // FIFO full -> waste remaining lanes this cycle, retry next
                 // cycle
        }
      }
    }
  }

  // =========================================================================
  // SEND FSM
  // =========================================================================
  void send_fsm() {
    Router_send_busy.write(false);
    Router_send_done.write(false);

    wait(); // avoid time0 glitches

    while (true) {
      do {
        wait();
      } while (!start.read() || !is_send.read());

      Router_send_busy.write(true);
      Router_send_done.write(false);

      if (is_mcast.read()) {
        do_send_multicast_native();
      } else {
        do_send_unicast();
      }

      Router_send_busy.write(false);

      wait();
      Router_send_done.write(true);
      wait();
      Router_send_done.write(false);
    }
  }

  // =========================================================================
  // RECV FSM
  // =========================================================================
  void recv_fsm() {
    Router_recv_busy.write(false);
    Router_recv_done.write(false);
    recv_dst_buf_valid.write(false);
    recv_dst_buf.write(0);

    wait(); // avoid time0 glitches

    while (true) {
      do {
        wait();
      } while (!start.read() || is_send.read());

      Router_recv_busy.write(true);
      Router_recv_done.write(false);

      // 1) read cmd from NoC
      NocCmd<T> cmd = Router_cmd_in.read();

      // 2) tell Core_Controller which dst_buf this recv will write
      recv_dst_buf.write(cmd.dst_buf);
      recv_dst_buf_valid.write(true);

      //  保證 valid 至少維持到下一個 posedge（Core_Controller 一定看得到）
      wait(clk.posedge_event());

      // 3) wait controller grant (scoreboard ready)
      do {
        wait(clk.posedge_event());
      } while (!recv_buf_grant.read());

      // ★關鍵修正：grant 被接受後就把 valid 拉低，避免跨到下一個 case
      recv_dst_buf_valid.write(false);
      if (!recv_buf_grant.read()) {
        SC_REPORT_FATAL(name(),
                        "RECV: do_recv() called without recv_buf_grant!");
      }
      // 4) recv payload
      do_recv(cmd);

      Router_recv_busy.write(false);

      wait();
      Router_recv_done.write(true);
      wait();
      Router_recv_done.write(false);

      recv_dst_buf_valid.write(false);
    }
  }

  // =========================================================================
  // SEND unicast: local SRAM -> NoC
  // =========================================================================
  void do_send_unicast() {
    NocCmd<T> cmd;
    cmd.src_x = src_x.read();
    cmd.src_y = src_y.read();
    cmd.dst_x = dst_x.read();
    cmd.dst_y = dst_y.read();
    cmd.src_buf = src_buf.read();
    cmd.dst_buf = dst_buf.read();
    cmd.src_offset = src_offset.read();
    cmd.dst_offset = dst_offset.read();
    cmd.length = length.read();

    cmd.is_mcast = false;
    cmd.mcast_num = 0;

    const uint16_t srcb = cmd.src_buf.to_uint();
    const uint16_t dstb = cmd.dst_buf.to_uint();
    const uint16_t len = cmd.length.to_uint();
    const uint16_t base = cmd.src_offset.to_uint();     // idx -> offset
    const uint16_t dst_base = cmd.dst_offset.to_uint(); // idx -> offset

    if (srcb >= bufs.size()) {
      SC_REPORT_ERROR(this->name(),
                      "Router do_send_unicast(): invalid src_buf index");
      return;
    }
    if (dstb >= bufs.size()) {
      SC_REPORT_ERROR(this->name(),
                      "Router do_send_unicast(): invalid dst_buf index");
      return;
    }
    auto *src_vec = bufs[srcb];
    if (!src_vec) {
      SC_REPORT_ERROR(
          this->name(),
          "Router do_send_unicast(): src_vec is nullptr (buf not bound)");
      return;
    }

    {
      const std::size_t vec_size = src_vec->size();
      const std::size_t cfg_size = cfg_buf_size(srcb);
      const std::size_t base_z = base;
      const std::size_t len_z = len;

      if (vec_size != cfg_size) {
        SC_REPORT_ERROR(this->name(),
                        "Router do_send_unicast(): src_vec->size() != "
                        "ActiveHWConfig::BUF_SIZES[src_buf]");
        return;
      }

      if (base_z + len_z > cfg_size) {
        SC_REPORT_ERROR(this->name(),
                        "Router do_send_unicast(): read out of range "
                        "(src_offset+len > configured src buf size)");
        return;
      }
    }
    {
      const std::size_t cfg_size = cfg_buf_size(dstb);
      const std::size_t dst_base_z = dst_base;
      const std::size_t len_z = len;

      if (dst_base_z + len_z > cfg_size) {
        SC_REPORT_ERROR(this->name(),
                        "Router do_send_unicast(): write out of range "
                        "(dst_offset+len > configured dst buf size)");
        return;
      }
    }

    Router_cmd_out.write(cmd);
    send_payload_chunked(src_vec, base, len);
  }

  // =========================================================================
  // SEND multicast (native): local SRAM -> NoC
  //   - 只送 1 個 is_mcast cmd（含 dest list）
  //   - payload 只注入 1 份 len 元素
  //   - NoC 內部負責複製/投遞到各 dst
  // =========================================================================
  void do_send_multicast_native() {
    const uint16_t srcb = src_buf.read().to_uint();
    const uint16_t len = length.read().to_uint();
    const uint16_t base = src_offset.read().to_uint(); //  idx -> offset

    if (srcb >= bufs.size()) {
      SC_REPORT_ERROR(
          this->name(),
          "Router do_send_multicast_native(): invalid src_buf index");
      return;
    }
    auto *src_vec = bufs[srcb];
    if (!src_vec) {
      SC_REPORT_ERROR(this->name(), "Router do_send_multicast_native(): "
                                    "src_vec is nullptr (buf not bound)");
      return;
    }

    {
      const std::size_t vec_size = src_vec->size();
      const std::size_t cfg_size = cfg_buf_size(srcb);
      const std::size_t base_z = base;
      const std::size_t len_z = len;

      if (vec_size != cfg_size) {
        SC_REPORT_ERROR(this->name(),
                        "Router do_send_multicast_native(): src_vec->size() != "
                        "ActiveHWConfig::BUF_SIZES[src_buf]");
        return;
      }

      if (base_z + len_z > cfg_size) {
        SC_REPORT_ERROR(this->name(),
                        "Router do_send_multicast_native(): read out of range "
                        "(src_offset+len > configured src buf size)");
        return;
      }
    }

    const int num = static_cast<int>(mcast_num.read().to_uint());
    if (num <= 0 || num > MAX_MCAST_DESTS) {
      SC_REPORT_ERROR(this->name(),
                      "Router do_send_multicast_native(): invalid mcast_num");
      return;
    }

    // build one multicast cmd
    NocCmd<T> mc;
    mc.src_x = src_x.read();
    mc.src_y = src_y.read();
    mc.src_buf = src_buf.read();
    mc.src_offset = src_offset.read(); //  idx -> offset
    mc.length = length.read();

    // optional: keep legacy dst_* fields meaningful (use dest[0]) for debug
    mc.dst_x = mcast_dst_x[0].read();
    mc.dst_y = mcast_dst_y[0].read();
    mc.dst_buf = mcast_dst_buf[0].read();
    mc.dst_offset = mcast_dst_offset[0].read(); //  idx -> offset

    mc.is_mcast = true;
    mc.mcast_num = static_cast<sc_dt::sc_uint<7>>(num);

    // fill dest list into cmd
    for (int di = 0; di < num; ++di) {
      const uint16_t dstb_di = mcast_dst_buf[di].read().to_uint();
      const uint16_t dst_base_di = mcast_dst_offset[di].read().to_uint();

      if (dstb_di >= bufs.size()) {
        SC_REPORT_ERROR(this->name(), "Router do_send_multicast_native(): "
                                      "invalid multicast dst_buf index");
        return;
      }

      if (static_cast<std::size_t>(dst_base_di) +
              static_cast<std::size_t>(len) >
          cfg_buf_size(dstb_di)) {
        SC_REPORT_ERROR(this->name(),
                        "Router do_send_multicast_native(): write out of range "
                        "(mcast dst_offset+len > configured dst buf size)");
        return;
      }

      mc.mcast_dsts[di].dst_x = mcast_dst_x[di].read();
      mc.mcast_dsts[di].dst_y = mcast_dst_y[di].read();
      mc.mcast_dsts[di].dst_buf = mcast_dst_buf[di].read();
      mc.mcast_dsts[di].dst_offset = mcast_dst_offset[di].read();
    }

    // inject multicast cmd once
    Router_cmd_out.write(mc);

    // inject payload once
    send_payload_chunked(src_vec, base, len);
  }
  // =========================================================================
  // RECV: NoC -> local SRAM (write shadow, Tcore commits)
  // =========================================================================
  void do_recv(const NocCmd<T> &cmd) {
    const uint16_t len = cmd.length.to_uint();
    const uint16_t dstb = cmd.dst_buf.to_uint();
    const uint16_t base = cmd.dst_offset.to_uint();

    if (dstb >= bufs.size()) {
      SC_REPORT_ERROR(this->name(), "Router do_recv(): invalid dst_buf index");
      for (uint16_t i = 0; i < len; ++i)
        (void)Router_data_in.read();
      return;
    }

    auto *dst_vec = bufs[dstb];
    auto *shadow_vec = shadow_bufs[dstb];

    if (!dst_vec) {
      SC_REPORT_ERROR(this->name(),
                      "Router do_recv(): dst_vec is nullptr (buf not bound)");
      for (uint16_t i = 0; i < len; ++i)
        (void)Router_data_in.read();
      return;
    }

    const std::size_t vec_size = dst_vec->size();
    const std::size_t cfg_size = cfg_buf_size(dstb);
    const std::size_t base_z = base;
    const std::size_t len_z = len;

    if (vec_size != cfg_size) {
      SC_REPORT_ERROR(this->name(), "Router do_recv(): dst_vec->size() != "
                                    "ActiveHWConfig::BUF_SIZES[dst_buf]");
      for (uint16_t i = 0; i < len; ++i)
        (void)Router_data_in.read();
      return;
    }

    if (base_z + len_z > cfg_size) {
      SC_REPORT_ERROR(this->name(),
                      "Router do_recv(): write out of range "
                      "(dst_offset+len > configured dst buf size)");
      for (uint16_t i = 0; i < len; ++i)
        (void)Router_data_in.read();
      return;
    }

    // no shadow -> direct write (fallback)
    if (!shadow_vec) {
      SC_REPORT_ERROR(this->name(), "Router do_recv(): shadow_bufs[dstb] is "
                                    "nullptr, write direct to sc_signal");
      uint16_t i = 0;
      while (i < len) {
        wait(clk.posedge_event());
        const int chunk = std::min<int>(NOC_LANES, (int)len - (int)i);
        for (int k = 0; k < chunk; ++k) {
          T v = Router_data_in.read();
          (*dst_vec)[base + i].write(v);
          ++i;
        }
      }
      return;
    }

    if (shadow_vec->size() < cfg_size) {
      SC_REPORT_ERROR(
          this->name(),
          "Router do_recv(): shadow smaller than configured buffer, resizing");
      shadow_vec->resize(cfg_size, T(0));
    }

    uint16_t i = 0;
    while (i < len) {
      // flit delay starts here (per cycle up to NOC_LANES)
      wait(clk.posedge_event());
      const int chunk = std::min<int>(NOC_LANES, (int)len - (int)i);
      for (int k = 0; k < chunk; ++k) {
        T v = Router_data_in.read();
        (*shadow_vec)[base + i] = v;
        ++i;
      }
    }
  }
};
