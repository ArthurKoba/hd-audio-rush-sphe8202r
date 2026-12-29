package ghidra.app.plugin.processors.sleigh;
import generic.jar.ResourceFile;
import ghidra.program.model.mem.ByteMemBufferImpl;
import ghidra.app.util.PseudoInstruction;
import java.math.BigInteger;
import java.util.Objects;
import ghidra.GhidraApplicationLayout;
import ghidra.framework.*;
import ghidra.program.model.lang.*;
import ghidra.pcode.emu.*;
import java.io.File;
public class CheckAdpcmFlags {
    static Language l;
    static PcodeThread<byte[]> cpu;
    static void put(String reg,int value){
        var r=l.getRegister(reg);
        cpu.getState().setConcrete(r.getAddress(),r.getNumBytes()==2?
            new byte[]{(byte)(value>>>8),(byte)value}:new byte[]{(byte)value});
    }
    static void expect(String reg,int value,int word) {
        var r=l.getRegister(reg);var mem=cpu.getState().inspectConcrete(r.getAddress(),r.getNumBytes());
        int v=mem.length==2?((mem[0]&255)<<8)|(mem[1]&255):mem[0]&255;
        if(v!=value)throw new AssertionError(Integer.toHexString(word)+" "+reg+" "+v+" expected "+value);
    }
    public static void main(String[] args)throws Exception{
        Application.initializeApplication(new GhidraApplicationLayout(new File(args[0])),new HeadlessGhidraApplicationConfiguration());
        var provider=new SleighLanguageProvider(new ResourceFile(new File(args[1])));
        l=Objects.requireNonNull(provider.getLanguage(new LanguageID("SunplusSPHEAudioDSP:BE:16:default")));
        var emu=new PcodeEmulator(l);
        cpu=emu.newThread();
        // slot-26 PM:1721 and 1754 test bit 3 before sign-extending a nibble.
        // 0xAA is NONE. With an ordinary parallel AR=AR move the flags
        // were derived from the restored AR, incorrectly taking NE for 1..7.
        var testPc=l.getDefaultSpace().getAddress(0x1721,true);
        emu.getSharedState().setConcrete(testPc,new byte[]{0x2b,(byte)0x82,(byte)0xaa,0x22,0x78,0x01});
        for(int nibble=0;nibble<16;nibble++){
            put("AR",nibble);put("AY0",8);put("AX0",nibble-16);put("AF",0x4567);
            put("AZF",nibble>>>3);put("ANF",1);put("AVF",1);
            cpu.overrideCounter(testPc);cpu.overrideContextWithDefault();cpu.stepInstruction();
            expect("AR",nibble,0x2b82aa);expect("AY0",8,0x2b82aa);expect("AF",0x4567,0x2b82aa);
            expect("AZF",nibble<8?1:0,0x2b82aa);expect("ANF",0,0x2b82aa);expect("AVF",0,0x2b82aa);
            cpu.stepInstruction();
            expect("AR",((nibble^8)-8)&0xffff,0x227801);
            need(cpu.getCounter().equals(testPc.add(6)),"nibble continuation");
        }
        for(int x=0;x<8;x++)for(int y=0;y<4;y++){
            int w=0x2b80aa|(x<<8)|(y<<11);
            for(int arch=0;arch<2;arch++)
                need(decode(w,arch).toString().startsWith("NONE"),"AND status form "+Integer.toHexString(w));
            need(!decode(w^1,0).toString().startsWith("NONE"),"parallel AND move");
        }
        System.out.println("PASS sign extension for 16 codes and NONE/AND register selectors");
    }

    static void need(boolean ok,String message){if(!ok)throw new AssertionError(message);}
    static void word(byte[] raw,int pc,int value){
        raw[pc*3]=(byte)(value>>>16);
        raw[pc*3+1]=(byte)(value>>>8);
        raw[pc*3+2]=(byte)value;
    }
    static PseudoInstruction decode(int bits,int arch)throws Exception{
        var a=l.getDefaultSpace().getAddress(0x100,true);
        byte[] raw=new byte[3];word(raw,0,bits);
        var mem=new ByteMemBufferImpl(a,raw,true);
        var ctx=new ProcessorContextImpl(l);
        ctx.setValue(l.getContextBaseRegister(),BigInteger.ZERO);
        ctx.setValue(l.getRegister("codec_arch_stack_mode"),BigInteger.valueOf(arch));
        return new PseudoInstruction(l.getAddressFactory(),a,l.parse(mem,ctx,false),mem,ctx);
    }
}
