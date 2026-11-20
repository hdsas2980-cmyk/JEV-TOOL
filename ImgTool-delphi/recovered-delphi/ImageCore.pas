unit ImageCore;

interface

uses
  Winapi.Windows, System.SysUtils, System.Types, System.Math, System.Classes,
  Vcl.Graphics;

type
  TOperationKind = (opGray, opLevels, opDeskew, opQuarterRotate, opBleach, opNegative);
  TOperationArray = array of TOperationKind;
  TLevelChannel = record
    LowInput: Byte;
    HighInput: Byte;
  end;
  TAdjustState = record
    Gray: Boolean;
    Negative: Boolean;
    AutoDeskew: Boolean;
    Angle: Single;
    CleanA: Boolean;
    Sigma: Byte;
    TextWeight: Byte;
    Background: Byte;
    ExpandEdges: Boolean;
    QuarterTurns: Integer;
    Levels: array[0..3] of TLevelChannel; // UI order: RGB composite, R, G, B
    Operations: TOperationArray;
  end;

procedure InitDefaultState(out State: TAdjustState);
procedure AddOperation(var State: TAdjustState; Op: TOperationKind);
procedure RemoveOperation(var State: TAdjustState; Op: TOperationKind);
function HasOperation(const State: TAdjustState; Op: TOperationKind): Boolean;
procedure NormalizeBitmap(Bitmap: TBitmap);
procedure ProcessBitmap(const Source: TBitmap; Dest: TBitmap; var State: TAdjustState);
procedure CropBitmap(const Source: TBitmap; const R: TRect; Dest: TBitmap);
procedure EraseBitmap(Bitmap: TBitmap; const P: TPoint; Diameter: Integer);
function EstimateDeskewAngle(const Bitmap: TBitmap): Single;

implementation

type
  PRGBTriple = ^TRGBTriple;
  TRGBTriple = packed record B, G, R: Byte; end;
  PRGBTripleArray = ^TRGBTripleArray;
  TRGBTripleArray = array[0..MaxInt div SizeOf(TRGBTriple)-1] of TRGBTriple;

function ClampByte(Value: Integer): Byte; inline;
begin
  if Value < 0 then Exit(0);
  if Value > 255 then Exit(255);
  Result := Value;
end;

procedure InitDefaultState(out State: TAdjustState);
var I: Integer;
begin
  FillChar(State, SizeOf(State), 0);
  State.Sigma := 50;
  State.TextWeight := 20;
  State.Background := 40;
  State.ExpandEdges := False;
  for I := 0 to 3 do
  begin
    State.Levels[I].LowInput := 0;
    State.Levels[I].HighInput := 255;
  end;
end;

function HasOperation(const State: TAdjustState; Op: TOperationKind): Boolean;
var I: Integer;
begin
  for I := 0 to High(State.Operations) do
    if State.Operations[I] = Op then Exit(True);
  Result := False;
end;

procedure AddOperation(var State: TAdjustState; Op: TOperationKind);
begin
  if HasOperation(State, Op) then Exit;
  SetLength(State.Operations, Length(State.Operations)+1);
  State.Operations[High(State.Operations)] := Op;
end;

procedure RemoveOperation(var State: TAdjustState; Op: TOperationKind);
var I, J: Integer;
begin
  for I := 0 to High(State.Operations) do
    if State.Operations[I] = Op then
    begin
      for J := I to High(State.Operations)-1 do
        State.Operations[J] := State.Operations[J+1];
      SetLength(State.Operations, Length(State.Operations)-1);
      Exit;
    end;
end;

procedure NormalizeBitmap(Bitmap: TBitmap);
var Tmp: TBitmap;
begin
  if Bitmap.PixelFormat = pf24bit then Exit;
  Tmp := TBitmap.Create;
  try
    Tmp.PixelFormat := pf24bit;
    Tmp.SetSize(Bitmap.Width, Bitmap.Height);
    Tmp.Canvas.Draw(0, 0, Bitmap);
    Bitmap.Assign(Tmp);
    Bitmap.PixelFormat := pf24bit;
  finally
    Tmp.Free;
  end;
end;

procedure CopyBitmap24(const Source: TBitmap; Dest: TBitmap);
begin
  Dest.Assign(Source);
  NormalizeBitmap(Dest);
end;

procedure BitmapToBytes(const Bitmap: TBitmap; out Data: TBytes);
var X, Y, W: Integer; Row: PRGBTripleArray; P: Integer;
begin
  W := Bitmap.Width;
  SetLength(Data, W * Bitmap.Height * 3);
  P := 0;
  for Y := 0 to Bitmap.Height-1 do
  begin
    Row := Bitmap.ScanLine[Bitmap.Height-1-Y];
    for X := 0 to W-1 do
    begin
      Data[P] := Row[X].B; Data[P+1] := Row[X].G; Data[P+2] := Row[X].R;
      Inc(P, 3);
    end;
  end;
end;

procedure BytesToBitmap(const Data: TBytes; W, H: Integer; Bitmap: TBitmap);
var X, Y, P: Integer; Row: PRGBTripleArray;
begin
  Bitmap.PixelFormat := pf24bit;
  Bitmap.SetSize(W, H);
  P := 0;
  for Y := 0 to H-1 do
  begin
    Row := Bitmap.ScanLine[H-1-Y];
    for X := 0 to W-1 do
    begin
      Row[X].B := Data[P]; Row[X].G := Data[P+1]; Row[X].R := Data[P+2];
      Inc(P, 3);
    end;
  end;
end;

procedure ApplyGray(Bitmap: TBitmap);
var X, Y, V: Integer; Row: PRGBTripleArray;
begin
  for Y := 0 to Bitmap.Height-1 do
  begin
    Row := Bitmap.ScanLine[Y];
    for X := 0 to Bitmap.Width-1 do
    begin
      // static_observed at 0x405784: B*0x1D2F2 + G*0x9645A + R*0x4C8B4, >>20.
      V := (Integer(Row[X].B)*$1D2F2 + Integer(Row[X].G)*$9645A +
            Integer(Row[X].R)*$4C8B4) shr 20;
      Row[X].B := V; Row[X].G := V; Row[X].R := V;
    end;
  end;
end;

procedure ApplyNegative(Bitmap: TBitmap);
var X, Y: Integer; Row: PRGBTripleArray;
begin
  for Y := 0 to Bitmap.Height-1 do
  begin
    Row := Bitmap.ScanLine[Y];
    for X := 0 to Bitmap.Width-1 do
    begin
      Row[X].B := Byte(not Row[X].B); Row[X].G := Byte(not Row[X].G); Row[X].R := Byte(not Row[X].R);
    end;
  end;
end;

procedure BuildLevelLut(LowIn, HighIn: Byte; out Lut: array of Byte);
var I, V, Span: Integer;
begin
  Span := Integer(HighIn)-Integer(LowIn);
  for I := 0 to 255 do
  begin
    if Span <= 1 then V := I
    else if I <= LowIn then V := 0
    else if I >= HighIn then V := 255
    else V := Round((I-LowIn)*255/Span);
    Lut[I] := ClampByte(V);
  end;
end;

procedure ApplyLevels(Bitmap: TBitmap; const State: TAdjustState);
var L0, LB, LG, LR: array[0..255] of Byte; X, Y: Integer; Row: PRGBTripleArray;
begin
  BuildLevelLut(State.Levels[0].LowInput, State.Levels[0].HighInput, L0);
  BuildLevelLut(State.Levels[1].LowInput, State.Levels[1].HighInput, LR);
  BuildLevelLut(State.Levels[2].LowInput, State.Levels[2].HighInput, LG);
  BuildLevelLut(State.Levels[3].LowInput, State.Levels[3].HighInput, LB);
  for Y := 0 to Bitmap.Height-1 do
  begin
    Row := Bitmap.ScanLine[Y];
    for X := 0 to Bitmap.Width-1 do
    begin
      Row[X].B := LB[L0[Row[X].B]];
      Row[X].G := LG[L0[Row[X].G]];
      Row[X].R := LR[L0[Row[X].R]];
    end;
  end;
end;

procedure GaussianBlur(const Source: TBitmap; Dest: TBitmap; Sigma: Double);
var Src, Tmp, Outp: TBytes; Kernel: array of Double; Radius, W, H, X, Y, C, K, P: Integer;
    Sum, Weight: Double; SX, SY: Integer;
begin
  W := Source.Width; H := Source.Height;
  if (W=0) or (H=0) then Exit;
  BitmapToBytes(Source, Src);
  SetLength(Tmp, Length(Src)); SetLength(Outp, Length(Src));
  if Sigma < 0.1 then Sigma := 0.1;
  Radius := Max(1, Ceil(3*Sigma));
  SetLength(Kernel, Radius*2+1); Sum := 0;
  for K := -Radius to Radius do
  begin
    Weight := Exp(-(K*K)/(2*Sigma*Sigma)); Kernel[K+Radius] := Weight; Sum := Sum+Weight;
  end;
  for K := 0 to High(Kernel) do Kernel[K] := Kernel[K]/Sum;
  for Y := 0 to H-1 do for X := 0 to W-1 do for C := 0 to 2 do
  begin
    Sum := 0;
    for K := -Radius to Radius do
    begin
      SX := EnsureRange(X+K, 0, W-1);
      Sum := Sum + Src[(Y*W+SX)*3+C]*Kernel[K+Radius];
    end;
    Tmp[(Y*W+X)*3+C] := ClampByte(Round(Sum));
  end;
  for Y := 0 to H-1 do for X := 0 to W-1 do for C := 0 to 2 do
  begin
    Sum := 0;
    for K := -Radius to Radius do
    begin
      SY := EnsureRange(Y+K, 0, H-1);
      Sum := Sum + Tmp[(SY*W+X)*3+C]*Kernel[K+Radius];
    end;
    Outp[(Y*W+X)*3+C] := ClampByte(Round(Sum));
  end;
  BytesToBitmap(Outp, W, H, Dest);
end;

procedure ApplyBleach(Bitmap: TBitmap; SigmaPos, TextWeight, Background: Integer);
var Blur: TBitmap; Src, Blr, Outp: TBytes; Lut: array[0..255] of Byte;
    I, D, MaxDiff, Threshold, Denom, V: Integer; F: Double;
begin
  Blur := TBitmap.Create;
  try
    // static_observed at 0x405444: sigma = sqrt((trackbar + 99) / 100).
    GaussianBlur(Bitmap, Blur, Sqrt((SigmaPos+99)/100));
    BitmapToBytes(Bitmap, Src); BitmapToBytes(Blur, Blr);
    SetLength(Outp, Length(Src)); MaxDiff := 0;
    for I := 0 to High(Src) do
    begin
      D := Integer(Blr[I])-Integer(Src[I]); if D < 0 then D := 0;
      Outp[I] := D; if D > MaxDiff then MaxDiff := D;
    end;
    if MaxDiff = 0 then MaxDiff := 1;
    Threshold := Background + 70; Denom := 185-(TextWeight+Background); if Denom < 1 then Denom := 1;
    // static_observed at 0x405598.
    for I := 0 to 255 do
    begin
      F := 255-(255/MaxDiff)*I; V := 0;
      if F >= Threshold then V := Round((F-Threshold)*255/Denom+0.5);
      Lut[I] := ClampByte(V);
    end;
    for I := 0 to High(Outp) do Outp[I] := Lut[Outp[I]];
    BytesToBitmap(Outp, Bitmap.Width, Bitmap.Height, Bitmap);
  finally
    Blur.Free;
  end;
end;

procedure RotateQuarter(Bitmap: TBitmap; Turns: Integer);
var Src, Dst: TBitmap; X, Y, T: Integer; SRow, DRow: PRGBTripleArray; P: TRGBTriple;
begin
  T := ((Turns mod 4)+4) mod 4; if T=0 then Exit;
  Src := TBitmap.Create; Dst := TBitmap.Create;
  try
    CopyBitmap24(Bitmap, Src); Dst.PixelFormat := pf24bit;
    if Odd(T) then Dst.SetSize(Src.Height, Src.Width) else Dst.SetSize(Src.Width, Src.Height);
    for Y := 0 to Src.Height-1 do
    begin
      SRow := Src.ScanLine[Src.Height-1-Y];
      for X := 0 to Src.Width-1 do
      begin
        P := SRow[X];
        case T of
          1: begin DRow := Dst.ScanLine[Dst.Height-1-X]; DRow[Dst.Width-1-Y] := P; end;
          2: begin DRow := Dst.ScanLine[Y]; DRow[Dst.Width-1-X] := P; end;
          3: begin DRow := Dst.ScanLine[X]; DRow[Y] := P; end;
        end;
      end;
    end;
    Bitmap.Assign(Dst);
  finally Src.Free; Dst.Free; end;
end;

procedure RotateAngle(Bitmap: TBitmap; Angle: Double; Expand: Boolean);
var Src, Dst: TBitmap; Rad, C, S, CX, CY, DCX, DCY, SX, SY: Double;
    W, H, NW, NH, X, Y, IX, IY: Integer; SRow, DRow: PRGBTripleArray;
begin
  if Abs(Angle)<0.001 then Exit;
  Src := TBitmap.Create; Dst := TBitmap.Create;
  try
    CopyBitmap24(Bitmap, Src); W:=Src.Width; H:=Src.Height; Rad:=DegToRad(Angle); C:=Cos(Rad); S:=Sin(Rad);
    if Expand then begin NW:=Ceil(Abs(W*C)+Abs(H*S)); NH:=Ceil(Abs(W*S)+Abs(H*C)); end
    else begin NW:=W; NH:=H; end;
    Dst.PixelFormat:=pf24bit; Dst.SetSize(NW,NH); Dst.Canvas.Brush.Color:=clWhite; Dst.Canvas.FillRect(Rect(0,0,NW,NH));
    CX:=(W-1)/2; CY:=(H-1)/2; DCX:=(NW-1)/2; DCY:=(NH-1)/2;
    for Y:=0 to NH-1 do begin DRow:=Dst.ScanLine[NH-1-Y]; for X:=0 to NW-1 do begin
      SX := (X-DCX)*C + (Y-DCY)*S + CX; SY := -(X-DCX)*S + (Y-DCY)*C + CY;
      IX:=Round(SX); IY:=Round(SY);
      if (IX>=0) and (IX<W) and (IY>=0) and (IY<H) then begin SRow:=Src.ScanLine[H-1-IY]; DRow[X]:=SRow[IX]; end;
    end; end;
    Bitmap.Assign(Dst);
  finally Src.Free; Dst.Free; end;
end;

function EstimateDeskewAngle(const Bitmap: TBitmap): Single;
var Data: TBytes; W,H,X,Y,I,A,MinBin,MaxBin,Bin,Step: Integer; Angle,Rad,Score,Best: Double; Hist: array of Integer;
begin
  // inferred replacement for the closed helper reached from 0x40413C.
  BitmapToBytes(Bitmap,Data); W:=Bitmap.Width; H:=Bitmap.Height; Best:=-1; Result:=0; Step:=Max(1,Min(W,H) div 600);
  for A:=-20 to 20 do begin Angle:=A*0.25; Rad:=DegToRad(Angle); MinBin:=-W; MaxBin:=H+W; SetLength(Hist,MaxBin-MinBin+1);
    for Y:=0 to H-1 do if (Y mod Step=0) then for X:=0 to W-1 do if (X mod Step=0) then begin
      I:=(Y*W+X)*3; if (Integer(Data[I])+Data[I+1]+Data[I+2])<360 then begin Bin:=Round(Y*Cos(Rad)+X*Sin(Rad))-MinBin; if (Bin>=0) and (Bin<Length(Hist)) then Inc(Hist[Bin]); end;
    end;
    Score:=0; for Bin:=0 to High(Hist) do Score:=Score+Sqr(Hist[Bin]);
    if Score>Best then begin Best:=Score; Result:=-Angle; end;
  end;
end;

procedure ProcessBitmap(const Source: TBitmap; Dest: TBitmap; var State: TAdjustState);
var I: Integer; A: Single;
begin
  CopyBitmap24(Source, Dest);
  for I := 0 to High(State.Operations) do
    case State.Operations[I] of
      opGray: ApplyGray(Dest);
      opLevels: ApplyLevels(Dest, State);
      opDeskew: begin A:=State.Angle; if State.AutoDeskew then begin A:=EstimateDeskewAngle(Dest); State.Angle:=A; end; RotateAngle(Dest,A,State.ExpandEdges); end;
      opQuarterRotate: RotateQuarter(Dest, State.QuarterTurns);
      opBleach: ApplyBleach(Dest, State.Sigma, State.TextWeight, State.Background);
      opNegative: ApplyNegative(Dest);
    end;
end;

procedure CropBitmap(const Source: TBitmap; const R: TRect; Dest: TBitmap);
var
  RR: TRect;
  T, W, H: Integer;
begin
  RR := R;
  if RR.Left > RR.Right then
  begin
    T := RR.Left; RR.Left := RR.Right; RR.Right := T;
  end;
  if RR.Top > RR.Bottom then
  begin
    T := RR.Top; RR.Top := RR.Bottom; RR.Bottom := T;
  end;
  IntersectRect(RR, RR, Rect(0, 0, Source.Width, Source.Height));
  if IsRectEmpty(RR) then
  begin
    Dest.Assign(Source);
    Exit;
  end;
  W := RR.Right - RR.Left;
  H := RR.Bottom - RR.Top;
  Dest.PixelFormat := pf24bit;
  Dest.SetSize(W, H);
  Dest.Canvas.CopyRect(Rect(0, 0, W, H), Source.Canvas, RR);
end;

procedure EraseBitmap(Bitmap: TBitmap; const P: TPoint; Diameter: Integer);
var R: TRect;
begin
  if Diameter<2 then Diameter:=2; R:=Rect(P.X-Diameter div 2,P.Y-Diameter div 2,P.X+(Diameter+1) div 2,P.Y+(Diameter+1) div 2);
  Bitmap.Canvas.Brush.Color:=clWhite; Bitmap.Canvas.Pen.Color:=clWhite; Bitmap.Canvas.Ellipse(R);
end;

end.
