package io.stamethyst.apotheosis.probe;

import android.app.Activity;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.view.WindowManager;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.TimeUnit;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/** Offline native runtime check. No network, launcher access, game files or saves. */
public final class MainActivity extends Activity {
    private TextView text;
    private Button start, fast;
    private volatile Process child;
    private volatile boolean closed;

    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        LinearLayout layout=new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(24,48,24,24);
        start=new Button(this); start.setText("运行 ARM64 校验（1线程 / 推荐）");
        layout.addView(start);
        fast=new Button(this); fast.setText("运行 ARM64 校验（2线程 / 对比）"); layout.addView(fast);
        text=new TextView(this); text.setTextIsSelectable(true);
        text.setText("此 APK 仅用于离线运行验证，不是游戏或改版启动器。\n\n它会解压公开 Python、NumPy、Rust 引擎和已打包的模型，按运行时配置执行参考向量。轻量策略版有 3 项，完整版有 9 项。可比较 1 / 2 线程；实测速度取决于设备。没有联网权限，不读取游戏存档。\n");
        ScrollView scroll=new ScrollView(this); scroll.addView(text);
        layout.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        setContentView(layout);
        start.setOnClickListener(new android.view.View.OnClickListener(){ public void onClick(android.view.View v){ launchProbe(1); }});
        fast.setOnClickListener(new android.view.View.OnClickListener(){public void onClick(android.view.View v){launchProbe(2);}});
    }
    private void launchProbe(final int threads){start.setEnabled(false);fast.setEnabled(false);new Thread(new Runnable(){public void run(){runProbe(threads);}},"apotheosis-probe").start();}
    private void show(final String s) { if(!closed) runOnUiThread(new Runnable(){public void run(){if(!closed) text.append(s+"\n");}}); }
    private void unzip(File root) throws IOException {
        if (!root.mkdirs()) throw new IOException("Cannot create private runtime directory");
        String boundary=root.getCanonicalPath()+File.separator;
        long size=0; byte[] buf=new byte[64*1024];
        try(ZipInputStream z=new ZipInputStream(getAssets().open("runtime.zip"))) {
            ZipEntry e;
            while((e=z.getNextEntry())!=null) {
                if(closed) throw new IOException("Cancelled");
                File f=new File(root,e.getName());
                if(!f.getCanonicalPath().startsWith(boundary)) throw new IOException("Invalid asset ZIP path");
                if(e.isDirectory()) {if(!f.mkdirs()&&!f.isDirectory())throw new IOException("Directory creation failed");}
                else {
                    File parent=f.getParentFile(); if(!parent.mkdirs()&&!parent.isDirectory()) throw new IOException("Directory creation failed");
                    try(FileOutputStream out=new FileOutputStream(f)) { int n; while((n=z.read(buf))>=0){size+=n;if(size>400L*1024*1024)throw new IOException("Runtime exceeds size limit");out.write(buf,0,n);} }
                }
                z.closeEntry();
            }
        }
    }
    private static void deleteGenerated(File f) {
        if(f==null)return;
        if(f.isDirectory()){File[] children=f.listFiles();if(children!=null)for(File c:children)deleteGenerated(c);}
        f.delete();
    }
    private void runProbe(int threads) {
        File job=null; Thread watchdog=null;
        try {
            job=new File(getFilesDir(),"probe-"+System.nanoTime());
            if(!job.mkdirs())throw new IOException("Cannot create job");
            File root=new File(job,"runtime"), output=new File(job,"output");
            show("解压运行时…"); unzip(root);
            if(closed)throw new IOException("Cancelled");
            File nativeDir=new File(getApplicationInfo().nativeLibraryDir);
            File runner=new File(nativeDir,"libapotheosis_runner.so");
            String profile="full";
            File pf=new File(root,"runtime-profile.json");
            if(pf.isFile()){
                try(BufferedReader cfg=new BufferedReader(new FileReader(pf))){StringBuilder js=new StringBuilder();String l;while((l=cfg.readLine())!=null)js.append(l);profile=new org.json.JSONObject(js.toString()).getString("profile");}
            }
            if(!profile.equals("policy")&&!profile.equals("map")&&!profile.equals("full"))throw new IOException("Unknown profile");
            show("启动 AArch64 原生解释器: "+profile+", "+threads+" 线程…");
            ProcessBuilder pb=new ProcessBuilder(runner.getAbsolutePath(),root.getAbsolutePath(),"probe",output.getAbsolutePath(),"0","--profile="+profile);
            pb.directory(job);pb.redirectErrorStream(true);
            pb.environment().put("LD_LIBRARY_PATH",nativeDir.getAbsolutePath());
            pb.environment().put("APOTHEOSIS_BLAS_THREADS",Integer.toString(threads));pb.environment().put("OMP_NUM_THREADS","1");
            child=pb.start();if(closed){child.destroyForcibly();throw new IOException("Cancelled");}child.getOutputStream().close();
            final Process proc=child;
            watchdog=new Thread(new Runnable(){public void run(){try{Thread.sleep(240_000);if(proc.isAlive()){show("超过4分钟，终止本次测试。");proc.destroyForcibly();}}catch(InterruptedException ignored){}}},"probe-timeout");watchdog.start();
            try(BufferedReader r=new BufferedReader(new InputStreamReader(proc.getInputStream(),StandardCharsets.UTF_8))){String line;while((line=r.readLine())!=null)show(line);}
            if(!proc.waitFor(10,TimeUnit.SECONDS)){proc.destroyForcibly();show("进程未正常退出");}else show("退出码："+proc.exitValue()+"。0 且 status=PASS 表示所有已选参考向量通过。");
        }catch(Exception e){show("FAIL: "+e);}
        finally{if(watchdog!=null)watchdog.interrupt();if(child!=null&&child.isAlive())child.destroyForcibly();child=null;deleteGenerated(job);if(!closed)runOnUiThread(new Runnable(){public void run(){if(!closed){start.setEnabled(true);fast.setEnabled(true);}}});}
    }
    @Override protected void onDestroy(){closed=true;Process p=child;if(p!=null&&p.isAlive())p.destroyForcibly();super.onDestroy();}
}
